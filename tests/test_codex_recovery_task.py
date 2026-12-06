"""Windows recovery installer contracts using an isolated in-memory scheduler."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "distribution/public/scripts/install-codex-recovery.ps1"
if not SCRIPT.is_file():
    SCRIPT = ROOT / "scripts/install-codex-recovery.ps1"
POWERSHELL = shutil.which("pwsh")
WINDOWS_WITH_WSL = sys.platform == "win32" and Path(
    os.environ.get("SystemRoot", "C:/Windows"), "System32/wsl.exe"
).is_file()
pytestmark = pytest.mark.skipif(
    not WINDOWS_WITH_WSL or not POWERSHELL,
    reason="requires Windows PowerShell Core and the system WSL executable",
)


MOCK_SCHEDULER = r"""
$global:RecoveryTasks = @{}
$global:RecoveryCalls = [ordered]@{registered=0; unregistered=0; launched=0}
function Get-ScheduledTask {
    [CmdletBinding()] param($TaskPath)
    return @($global:RecoveryTasks.Values)
}
function New-ScheduledTaskAction {
    param($Execute, $Argument)
    return [pscustomobject]@{Execute=$Execute; Arguments=$Argument}
}
function New-ScheduledTaskTrigger {
    param([switch]$AtLogOn, $User, [switch]$Once, $At, $RepetitionInterval)
    return [pscustomobject]@{
        Logon=[bool]$AtLogOn; User=$User; Once=[bool]$Once
        At=$At; RepetitionInterval=$RepetitionInterval
        UserId=$User
        CimClass=[pscustomobject]@{CimClassName=$(if($AtLogOn){
          'MSFT_TaskLogonTrigger'}else{'MSFT_TaskTimeTrigger'})}
        Repetition=[pscustomobject]@{Interval=$(if($Once){'PT5M'}else{$null});Duration=$null}
    }
}
function New-ScheduledTaskPrincipal {
    param($UserId, $LogonType, $RunLevel)
    return [pscustomobject]@{UserId=$UserId; LogonType=$LogonType; RunLevel=$RunLevel}
}
function New-ScheduledTaskSettingsSet {
    param($MultipleInstances, $ExecutionTimeLimit, [switch]$StartWhenAvailable,
        [switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries)
    return [pscustomobject]@{
        MultipleInstances=$MultipleInstances
        ExecutionTimeLimit=[Xml.XmlConvert]::ToString($ExecutionTimeLimit)
        StartWhenAvailable=[bool]$StartWhenAvailable
        Enabled=$true
    }
}
function New-ScheduledTask {
    param($Action, $Trigger, $Principal, $Settings, $Description)
    return [pscustomobject]@{
        TaskName=''; TaskPath='\'; Actions=@($Action); Triggers=@($Trigger)
        Principal=$Principal; Settings=$Settings; Description=$Description; State='Ready'
    }
}
function Register-ScheduledTask {
    [CmdletBinding()] param($TaskName, $TaskPath, $InputObject, [switch]$Force)
    if ($global:RecoveryTasks.ContainsKey($TaskName) -and -not $Force) { throw 'exists' }
    $global:RecoveryCalls.registered++
    $InputObject.TaskName=$TaskName
    $InputObject.TaskPath=$TaskPath
    $global:RecoveryTasks[$TaskName]=$InputObject
    return $InputObject
}
function Unregister-ScheduledTask {
    [CmdletBinding(SupportsShouldProcess)] param($TaskName, $TaskPath)
    $global:RecoveryCalls.unregistered++
    [void]$global:RecoveryTasks.Remove($TaskName)
}
function Get-ScheduledTaskInfo {
    [CmdletBinding()] param($TaskName, $TaskPath)
    return [pscustomobject]@{
        LastRunTime=[datetime]'2001-01-01'; LastTaskResult=0
        NextRunTime=[datetime]'2001-01-01T00:05:00'
    }
}
function Start-ScheduledTask { throw 'The installer must not start tasks.' }
"""


def run_installer(tmp_path, operation, **overrides):
    arguments = {
        "Distribution": "Ubuntu-Example",
        "ConnectionConfig": "/home/user/private/example.json",
        "ProjectId": "example",
        "PaperProjectPath": "/home/user/.local/bin/paper-project",
        **overrides,
    }
    payload = tmp_path / "parameters.json"
    payload.write_text(json.dumps(arguments), encoding="utf-8")
    harness = tmp_path / "harness.ps1"
    local_installer = tmp_path / SCRIPT.name
    local_installer.write_bytes(SCRIPT.read_bytes())
    harness.write_text(
        "param($Installer, $Parameters)\n$ErrorActionPreference='Stop'\n"
        + MOCK_SCHEDULER
        + "\n$params=Get-Content -LiteralPath $Parameters -Raw | ConvertFrom-Json -AsHashtable\n"
        + operation,
        encoding="utf-8",
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(harness),
             "-Installer", str(local_installer), "-Parameters", str(payload)],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_plan_does_not_register_or_launch(tmp_path):
    result = run_installer(tmp_path, r"""
$plan=(& $Installer @params -Action Plan | Out-String) | ConvertFrom-Json
@{plan=$plan;calls=$global:RecoveryCalls} | ConvertTo-Json -Depth 10
""")
    assert result["plan"]["status"] == "planned"
    assert result["calls"] == {"registered": 0, "unregistered": 0, "launched": 0}
    assert result["plan"]["executable"].lower().endswith("windows\\system32\\wsl.exe")
    assert "codex-recover" in result["plan"]["arguments"]


def test_install_has_current_user_logon_five_minute_retry_and_low_privilege(tmp_path):
    result = run_installer(tmp_path, r"""
$result=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$task=$global:RecoveryTasks[$result.task_name]
@{result=$result;task=$task;calls=$global:RecoveryCalls} | ConvertTo-Json -Depth 12
""")
    assert result["result"]["status"] == "installed"
    task = result["task"]
    assert task["Principal"]["LogonType"] == "Interactive"
    assert task["Principal"]["RunLevel"] == "Limited"
    assert task["Triggers"][0]["Logon"] is True
    assert task["Triggers"][0]["User"] == task["Principal"]["UserId"]
    assert task["Triggers"][1]["RepetitionInterval"]["TotalMinutes"] == 5
    assert task["Settings"]["MultipleInstances"] == "IgnoreNew"
    assert task["Settings"]["ExecutionTimeLimit"] == "PT4M"
    assert len(task["Actions"]) == 1
    assert result["calls"]["registered"] == 1


def test_repeat_install_status_and_remove_only_owned_binding(tmp_path):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$other=$params.Clone(); $other.ProjectId='second'
$second=(& $Installer @other -Action Install | Out-String) | ConvertFrom-Json
$again=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$status=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
$removed=(& $Installer @params -Action Remove | Out-String) | ConvertFrom-Json
$absent=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
@{first=$first;second=$second;again=$again;status=$status;removed=$removed
  absent=$absent;remaining=@($global:RecoveryTasks.Keys);calls=$global:RecoveryCalls} |
  ConvertTo-Json -Depth 12
""")
    assert result["again"]["status"] == "already_installed"
    assert result["status"]["configuration_matches"] is True
    assert result["absent"]["status"] == "absent"
    assert result["remaining"] == [result["second"]["task_name"]]
    assert result["first"]["task_name"] != result["second"]["task_name"]
    assert result["calls"]["registered"] == 2
    assert result["calls"]["unregistered"] == 1


def test_distribution_connection_and_project_have_distinct_task_identities(tmp_path):
    result = run_installer(tmp_path, r"""
$names=@()
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$names+= $first.task_name
foreach($field in @('Distribution','ConnectionConfig','ProjectId')) {
  $other=$params.Clone()
  switch($field) {
    Distribution { $other.Distribution='Ubuntu-Second' }
    ConnectionConfig { $other.ConnectionConfig='/home/user/private/second.json' }
    ProjectId { $other.ProjectId='second' }
  }
  $entry=(& $Installer @other -Action Install | Out-String) | ConvertFrom-Json
  $names+= $entry.task_name
}
@{names=$names;calls=$global:RecoveryCalls} | ConvertTo-Json -Depth 5
""")
    assert len(set(result["names"])) == 4
    assert result["calls"]["registered"] == 4


def test_owned_cli_path_update_and_repeat_removal_are_idempotent(tmp_path):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$updatedParams=$params.Clone()
$updatedParams.PaperProjectPath='/home/user/new-install/bin/paper-project'
$updated=(& $Installer @updatedParams -Action Install | Out-String) | ConvertFrom-Json
$again=(& $Installer @updatedParams -Action Install | Out-String) | ConvertFrom-Json
& $Installer @updatedParams -Action Remove | Out-Null
& $Installer @updatedParams -Action Remove | Out-Null
@{first=$first;updated=$updated;again=$again;calls=$global:RecoveryCalls} |
  ConvertTo-Json -Depth 10
""")
    assert result["updated"]["status"] == "updated"
    assert result["updated"]["task_name"] == result["first"]["task_name"]
    assert result["again"]["status"] == "already_installed"
    assert result["calls"]["registered"] == 2
    assert result["calls"]["unregistered"] == 1


def test_status_detects_and_install_repairs_owned_schedule_drift(tmp_path):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$global:RecoveryTasks[$first.task_name].Triggers[1].Repetition.Interval='PT1M'
$status=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
$repair=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$after=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
@{status=$status;repair=$repair;after=$after;calls=$global:RecoveryCalls} |
  ConvertTo-Json -Depth 10
""")
    assert result["status"]["configuration_matches"] is False
    assert result["repair"]["status"] == "updated"
    assert result["after"]["configuration_matches"] is True
    assert result["calls"]["registered"] == 2


def test_scheduler_account_normalization_preserves_exact_owner(tmp_path):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$name=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$global:RecoveryTasks[$first.task_name].Principal.UserId=$name
$global:RecoveryTasks[$first.task_name].Triggers[0].UserId=$name
$status=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
$again=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$global:RecoveryTasks[$first.task_name].Triggers[0].UserId='S-1-5-18'
$wrongOwner=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
@{status=$status;again=$again;wrongOwner=$wrongOwner;calls=$global:RecoveryCalls} |
  ConvertTo-Json -Depth 10
""")
    assert result["status"]["configuration_matches"] is True
    assert result["again"]["status"] == "already_installed"
    assert result["wrongOwner"]["configuration_matches"] is False
    assert result["calls"]["registered"] == 1


def test_exact_legacy_action_migrates_in_place_after_ownership_verification(tmp_path):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
. $Installer @params -Action Plan | Out-Null
$task=$global:RecoveryTasks[$first.task_name]
$metadata=$task.Description | ConvertFrom-Json
$legacy=Get-RecoveryLegacyArguments $metadata
$task.Actions[0].Arguments=$legacy
$metadata.action_sha256=Get-RecoveryDigest ($task.Actions[0].Execute + "`n" + $legacy)
$task.Description=$metadata | ConvertTo-Json -Compress
$before=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
$updated=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$after=(& $Installer @params -Action Status | Out-String) | ConvertFrom-Json
@{first=$first;before=$before;updated=$updated;after=$after;legacy=$legacy
  current=$global:RecoveryTasks[$first.task_name].Actions[0].Arguments
  calls=$global:RecoveryCalls} | ConvertTo-Json -Depth 10
""")
    assert result["before"]["status"] == "installed"
    assert result["before"]["configuration_matches"] is False
    assert result["updated"]["status"] == "updated"
    assert result["updated"]["task_name"] == result["first"]["task_name"]
    assert result["after"]["configuration_matches"] is True
    assert result["legacy"].startswith('"--distribution" "Ubuntu-Example" "--exec"')
    assert result["current"].startswith('--distribution Ubuntu-Example --exec ')
    assert result["calls"]["registered"] == 2


def test_legacy_migration_rejects_an_unmatched_stored_action_hash(tmp_path):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
. $Installer @params -Action Plan | Out-Null
$task=$global:RecoveryTasks[$first.task_name]
$metadata=$task.Description | ConvertFrom-Json
$task.Actions[0].Arguments=Get-RecoveryLegacyArguments $metadata
$denied=$false
try { & $Installer @params -Action Install | Out-Null } catch { $denied=$true }
@{denied=$denied;calls=$global:RecoveryCalls} | ConvertTo-Json -Depth 4
""")
    assert result["denied"] is True
    assert result["calls"]["registered"] == 1


@pytest.mark.parametrize("field,value", [
    ("ConnectionConfig", "/home/user/../other.json"),
    ("ConnectionConfig", "/home/user/a\nb.json"),
    ("ConnectionConfig", "relative.json"),
    ("PaperProjectPath", "/bin/sh"),
    ("ProjectId", "example --other"),
    ("Distribution", "Ubuntu extra"),
    ("Distribution", 'Ubuntu"extra'),
])
def test_invalid_arguments_cannot_register(tmp_path, field, value):
    result = run_installer(tmp_path, r"""
$caught=$false
try { & $Installer @params -Action Install | Out-Null } catch { $caught=$true }
@{caught=$caught;calls=$global:RecoveryCalls} | ConvertTo-Json
""", **{field: value})
    assert result["caught"] is True
    assert result["calls"]["registered"] == 0


@pytest.mark.parametrize("tamper", [
    "$task.Description='{}'",
    "$task.Actions[0].Arguments='--exec /bin/sh'",
    "$task.Principal.RunLevel='Highest'",
])
def test_foreign_or_modified_task_cannot_be_removed_or_replaced(tmp_path, tamper):
    result = run_installer(tmp_path, r"""
$first=(& $Installer @params -Action Install | Out-String) | ConvertFrom-Json
$task=$global:RecoveryTasks[$first.task_name]
""" + tamper + r"""
$denied=@()
foreach($action in @('Install','Remove','Status')) {
  try { & $Installer @params -Action $action | Out-Null; $denied+= $false }
  catch { $denied+= $true }
}
@{denied=$denied;remaining=$global:RecoveryTasks.Count;calls=$global:RecoveryCalls} |
  ConvertTo-Json -Depth 5
""")
    assert result["denied"] == [True, True, True]
    assert result["remaining"] == 1
    assert result["calls"]["registered"] == 1
    assert result["calls"]["unregistered"] == 0


def test_quoted_config_is_one_windows_argument_without_a_shell(tmp_path):
    value = '/home/user/private/a "quoted" $(example); file.json'
    result = run_installer(tmp_path, r"""
$result=(& $Installer @params -Action Plan | Out-String) | ConvertFrom-Json
$result | ConvertTo-Json -Depth 10
""", ConnectionConfig=value)
    arguments = result["arguments"]
    assert '--exec /home/user/.local/bin/paper-project codex-recover ' in arguments
    parse = ctypes.windll.shell32.CommandLineToArgvW
    parse.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(ctypes.c_wchar_p)
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    count = ctypes.c_int()
    parsed = parse("wsl.exe " + arguments, ctypes.byref(count))
    try:
        actual = [parsed[index] for index in range(count.value)]
    finally:
        free(ctypes.cast(parsed, ctypes.c_void_p))
    assert actual == [
        "wsl.exe", "--distribution", "Ubuntu-Example", "--exec",
        "/home/user/.local/bin/paper-project", "codex-recover",
        "--connection-config", value, "--project-id", "example",
    ]
    assert "powershell" not in arguments.lower()
    assert " sh " not in arguments


@pytest.mark.skipif(
    not os.environ.get("WEBPAPERWRITING_TEST_WSL_DISTRIBUTION"),
    reason="set an explicitly selected WSL distribution for the harmless native argv check",
)
@pytest.mark.parametrize("value", [
    "two words", 'literal "quotes"', "literal;semicolon", "$(not-a-command)",
    "中文 filename with spaces",
])
def test_native_wsl_exec_preserves_arguments_without_executing_a_shell(tmp_path, value):
    result = run_installer(tmp_path, r"""
$tokens=$null; $parseErrors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($Installer,[ref]$tokens,[ref]$parseErrors)
if(@($parseErrors).Count) { throw 'Installer parser errors' }
$helper=$ast.Find({param($node)
  $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
  $node.Name -eq 'ConvertTo-RecoveryWindowsArgument'},$true)
. ([scriptblock]::Create($helper.Extent.Text))
$info=[Diagnostics.ProcessStartInfo]::new()
$info.FileName=Join-Path ([Environment]::GetFolderPath('Windows')) 'System32\wsl.exe'
$info.Arguments='--distribution ' + $params.Distribution +
  ' --exec /usr/bin/printf "%s" ' + (ConvertTo-RecoveryWindowsArgument $params.ConnectionConfig)
$info.UseShellExecute=$false; $info.CreateNoWindow=$true
$info.RedirectStandardOutput=$true; $info.RedirectStandardError=$true
$info.StandardOutputEncoding=[Text.UTF8Encoding]::new($false)
$info.StandardErrorEncoding=[Text.UTF8Encoding]::new($false)
$process=[Diagnostics.Process]::new(); $process.StartInfo=$info
[void]$process.Start()
$output=$process.StandardOutput.ReadToEndAsync()
$errors=$process.StandardError.ReadToEndAsync()
$process.WaitForExit()
@{exit_code=$process.ExitCode;stdout=$output.GetAwaiter().GetResult()
  stderr=$errors.GetAwaiter().GetResult();calls=$global:RecoveryCalls} | ConvertTo-Json -Depth 4
""", Distribution=os.environ["WEBPAPERWRITING_TEST_WSL_DISTRIBUTION"], ConnectionConfig=value)
    assert result["exit_code"] == 0, result["stderr"]
    assert result["stdout"] == value
    assert result["calls"]["registered"] == 0
