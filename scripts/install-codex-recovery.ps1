#requires -Version 5.1
<#
.SYNOPSIS
Register the current user's project-scoped Codex request recovery task.
.DESCRIPTION
Install is explicit. Status and Plan do not register or start a task. The task
uses WSL to invoke the supplied absolute paper-project CLI for one registered
connection and project. Existing tasks require matching ownership metadata,
principal, executable and arguments before this script can update or remove them.
.EXAMPLE
.\install-codex-recovery.ps1 -Action Install -Distribution Ubuntu `
  -ConnectionConfig /home/user/.config/webpaperwriting/study.json `
  -ProjectId study -PaperProjectPath /home/user/.local/bin/paper-project
#>
[CmdletBinding()]
param(
    [ValidateSet('Plan', 'Install', 'Status', 'Remove')]
    [string]$Action = 'Status',
    [Parameter(Mandatory = $true)]
    [string]$Distribution,
    [Parameter(Mandatory = $true)]
    [string]$ConnectionConfig,
    [Parameter(Mandatory = $true)]
    [string]$ProjectId,
    [Parameter(Mandatory = $true)]
    [string]$PaperProjectPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$recoverySchema = 'webpaperwriting.codex-recovery-task.v1'

function Assert-RecoveryArgument {
    param([string]$Value, [string]$Name)
    if ([string]::IsNullOrWhiteSpace($Value) -or $Value.Length -gt 4096 -or
        $Value -match '[\x00-\x1f\x7f]') {
        throw "$Name must be a nonempty bounded string without control characters."
    }
}

function Assert-RecoveryPosixPath {
    param([string]$Value, [string]$Name)
    Assert-RecoveryArgument $Value $Name
    if (-not $Value.StartsWith('/') -or $Value.Contains('\') -or
        $Value -match '//|/(\.|\.\.)(/|$)' -or $Value.EndsWith('/')) {
        throw "$Name must be an absolute canonical POSIX file path."
    }
}

function Get-RecoveryDigest {
    param([string]$Text)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $algorithm.ComputeHash([Text.Encoding]::UTF8.GetBytes($Text))
        return ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
    } finally {
        $algorithm.Dispose()
    }
}

function ConvertTo-RecoveryWindowsArgument {
    param([string]$Value, [switch]$AlwaysQuote)
    if (-not $AlwaysQuote -and $Value.Length -gt 0 -and $Value -notmatch '[\s"]') {
        return $Value
    }
    # CommandLineToArgvW rules, including backslashes before quotes and at EOF.
    $quoted = [Text.StringBuilder]::new()
    [void]$quoted.Append('"')
    $slashes = 0
    foreach ($character in $Value.ToCharArray()) {
        if ($character -eq '\') {
            $slashes++
        } elseif ($character -eq '"') {
            [void]$quoted.Append('\', (2 * $slashes + 1))
            [void]$quoted.Append('"')
            $slashes = 0
        } else {
            [void]$quoted.Append('\', $slashes)
            [void]$quoted.Append($character)
            $slashes = 0
        }
    }
    [void]$quoted.Append('\', (2 * $slashes))
    [void]$quoted.Append('"')
    return $quoted.ToString()
}

function Get-RecoveryArguments {
    param([object]$Binding)
    # WSL parses its option prefix itself. Its fixed flags and restricted
    # distribution identifier must remain unquoted before --exec.
    $arguments = @(
        $Binding.paper_project, 'codex-recover', '--connection-config',
        $Binding.connection_config, '--project-id', $Binding.project_id
    )
    return ('--distribution ' + $Binding.distribution + ' --exec ' +
        (($arguments | ForEach-Object {
            ConvertTo-RecoveryWindowsArgument ([string]$_)
        }) -join ' '))
}

function Get-RecoveryLegacyArguments {
    param([object]$Binding)
    # Recognize only the exact formerly emitted action for ownership-preserving
    # migration. This format is never used for a newly registered action.
    $arguments = @(
        '--distribution', $Binding.distribution, '--exec', $Binding.paper_project,
        'codex-recover', '--connection-config', $Binding.connection_config,
        '--project-id', $Binding.project_id
    )
    return (($arguments | ForEach-Object {
        ConvertTo-RecoveryWindowsArgument ([string]$_) -AlwaysQuote
    }) -join ' ')
}

function Get-RecoveryPrincipalSid {
    param([string]$UserId)
    if ($UserId.StartsWith('S-1-')) {
        return ([Security.Principal.SecurityIdentifier]::new($UserId)).Value
    }
    $account = [Security.Principal.NTAccount]::new($UserId)
    return $account.Translate([Security.Principal.SecurityIdentifier]).Value
}

function Get-RecoveryOwnedTask {
    param([string]$Name, [string]$OwnerSid, [string]$Identity, [string]$WslPath)
    $tasks = @(Get-ScheduledTask -TaskPath '\' -ErrorAction Stop |
        Where-Object { $_.TaskName -ceq $Name })
    if ($tasks.Count -eq 0) {
        return $null
    }
    if ($tasks.Count -ne 1) {
        throw 'Recovery task name has more than one match.'
    }
    $task = $tasks[0]
    try {
        $metadata = $task.Description | ConvertFrom-Json -ErrorAction Stop
        if ($metadata.schema -cne $recoverySchema -or
            $metadata.owner_sid -cne $OwnerSid -or $metadata.identity -cne $Identity -or
            (Get-RecoveryPrincipalSid $task.Principal.UserId) -cne $OwnerSid -or
            [string]$task.Principal.LogonType -cne 'Interactive' -or
            [string]$task.Principal.RunLevel -cne 'Limited' -or
            @($task.Actions).Count -ne 1) {
            throw 'Metadata or principal differs.'
        }
        Assert-RecoveryPosixPath $metadata.paper_project 'Recorded PaperProjectPath'
        if (-not $metadata.paper_project.EndsWith('/paper-project', [StringComparison]::Ordinal)) {
            throw 'Recorded CLI differs.'
        }
        $recordedIdentity = @(
            $metadata.owner_sid, $metadata.distribution.ToLowerInvariant(),
            $metadata.connection_config, $metadata.project_id
        ) | ConvertTo-Json -Compress
        $recordedArguments = Get-RecoveryArguments $metadata
        $legacyArguments = Get-RecoveryLegacyArguments $metadata
        $actualArguments = $task.Actions[0].Arguments
        if ((Get-RecoveryDigest $recordedIdentity) -cne $Identity -or
            $task.Actions[0].Execute -ine $WslPath -or
            ($actualArguments -cne $recordedArguments -and $actualArguments -cne $legacyArguments) -or
            $metadata.action_sha256 -cne (Get-RecoveryDigest ($WslPath + "`n" + $actualArguments))) {
            throw 'Recorded action or binding differs.'
        }
    } catch {
        throw 'Existing task failed exact ownership verification. It was left unchanged.'
    }
    return $task
}

function Test-RecoverySchedule {
    param([object]$Task, [string]$OwnerSid)
    try {
        $triggers = @($Task.Triggers)
        return ($triggers.Count -eq 2 -and
            $triggers[0].CimClass.CimClassName -ceq 'MSFT_TaskLogonTrigger' -and
            (Get-RecoveryPrincipalSid $triggers[0].UserId) -ceq $OwnerSid -and
            $triggers[1].CimClass.CimClassName -ceq 'MSFT_TaskTimeTrigger' -and
            $triggers[1].Repetition.Interval -ceq 'PT5M' -and
            [string]::IsNullOrEmpty($triggers[1].Repetition.Duration) -and
            [string]$Task.Settings.MultipleInstances -ceq 'IgnoreNew' -and
            $Task.Settings.ExecutionTimeLimit -ceq 'PT4M' -and
            $Task.Settings.StartWhenAvailable -eq $true -and
            $Task.Settings.Enabled -eq $true)
    } catch {
        return $false
    }
}

Assert-RecoveryArgument $Distribution 'Distribution'
if ($Distribution -cnotmatch '^[A-Za-z0-9_.-]{1,128}$' -or $Distribution.StartsWith('-')) {
    throw 'Distribution must use a bounded alphanumeric WSL distribution identifier.'
}
Assert-RecoveryPosixPath $ConnectionConfig 'ConnectionConfig'
Assert-RecoveryPosixPath $PaperProjectPath 'PaperProjectPath'
if (-not $PaperProjectPath.EndsWith('/paper-project', [StringComparison]::Ordinal)) {
    throw 'PaperProjectPath must identify the absolute paper-project CLI.'
}
if ($ProjectId -cnotmatch '^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$') {
    throw 'ProjectId must be a registered project identifier.'
}
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'This installer requires Windows Task Scheduler.'
}

$ownerSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$wslPath = Join-Path ([Environment]::GetFolderPath('Windows')) 'System32\wsl.exe'
if (-not [IO.File]::Exists($wslPath)) {
    throw 'The Windows system WSL executable is unavailable.'
}
$identityText = @($ownerSid, $Distribution.ToLowerInvariant(), $ConnectionConfig, $ProjectId) |
    ConvertTo-Json -Compress
$identity = Get-RecoveryDigest $identityText
$taskName = 'webPaperWriting-CodexRecovery-' + $identity.Substring(0, 32)
$binding = [ordered]@{
    schema = $recoverySchema
    owner_sid = $ownerSid
    identity = $identity
    distribution = $Distribution
    connection_config = $ConnectionConfig
    project_id = $ProjectId
    paper_project = $PaperProjectPath
}
$arguments = Get-RecoveryArguments ([pscustomobject]$binding)
$binding.action_sha256 = Get-RecoveryDigest ($wslPath + "`n" + $arguments)
$description = $binding | ConvertTo-Json -Compress
$result = [ordered]@{
    schema = $recoverySchema
    action = $Action.ToLowerInvariant()
    task_name = $taskName
    task_path = '\'
    binding = $binding
    executable = $wslPath
    arguments = $arguments
    schedule = [ordered]@{
        at_current_user_logon = $true
        retry_interval_minutes = 5
        logon_type = 'Interactive'
        run_level = 'Limited'
        multiple_instances = 'IgnoreNew'
        execution_time_limit_minutes = 4
    }
}

if ($Action -eq 'Plan') {
    $result.status = 'planned'
    $result | ConvertTo-Json -Depth 6
    return
}

$existing = Get-RecoveryOwnedTask $taskName $ownerSid $identity $wslPath
if ($Action -eq 'Remove') {
    if ($null -ne $existing) {
        Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false -ErrorAction Stop
    }
    $result.status = 'absent'
} elseif ($Action -eq 'Status') {
    $result.status = if ($null -eq $existing) { 'absent' } else { 'installed' }
    if ($null -ne $existing) {
        $result.configuration_matches = ($existing.Description -ceq $description -and
            (Test-RecoverySchedule $existing $ownerSid))
        $result.scheduler_state = [string]$existing.State
        $information = Get-ScheduledTaskInfo -TaskName $taskName -TaskPath '\' -ErrorAction Stop
        $result.last_run_time = $information.LastRunTime.ToString('o')
        $result.last_task_result = $information.LastTaskResult
        $result.next_run_time = $information.NextRunTime.ToString('o')
    }
} elseif ($null -ne $existing -and $existing.Description -ceq $description -and
    (Test-RecoverySchedule $existing $ownerSid)) {
    $result.status = 'already_installed'
} else {
    $scheduledAction = New-ScheduledTaskAction -Execute $wslPath -Argument $arguments
    $logon = New-ScheduledTaskTrigger -AtLogOn -User $ownerSid
    $retry = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(5)) `
        -RepetitionInterval ([TimeSpan]::FromMinutes(5))
    $principal = New-ScheduledTaskPrincipal -UserId $ownerSid -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit ([TimeSpan]::FromMinutes(4)) -StartWhenAvailable `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $definition = New-ScheduledTask -Action $scheduledAction -Trigger @($logon, $retry) `
        -Principal $principal -Settings $settings -Description $description
    $register = @{
        TaskName = $taskName
        TaskPath = '\'
        InputObject = $definition
        ErrorAction = 'Stop'
    }
    if ($null -ne $existing) {
        $register.Force = $true
    }
    Register-ScheduledTask @register | Out-Null
    $verified = Get-RecoveryOwnedTask $taskName $ownerSid $identity $wslPath
    if ($null -eq $verified -or $verified.Description -cne $description -or
        -not (Test-RecoverySchedule $verified $ownerSid)) {
        throw 'Recovery task registration could not be read back.'
    }
    $result.status = if ($null -eq $existing) { 'installed' } else { 'updated' }
}
$result | ConvertTo-Json -Depth 6
