"""Project onboarding and explicit, recoverable connection lifecycle.

Local setup never creates account credentials. It prepares the manuscript
workspace, a private connection draft and the next supported upstream action.
Existing fully registered connections can opt into generation-checked writes.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from paper_studio.bootstrap.workspace import initialize, _project_metadata
from paper_studio.security.policy import encoded, fail, load_config, no_links, sha
from paper_studio.binding.lifecycle import FIELD, describe_binding, transition, validate
from paper_studio.writing_route import CHAT_WRITING_GUIDANCE

SCHEMA = 'webpaperwriting.project-setup.v1'
SETUP_FILE = 'PROJECT_SETUP.json'


def _write_new(path, value):
    from paper_studio.bootstrap.workspace import _atomic
    _atomic(no_links(Path(path)), encoded(value), exclusive=True)


def _read_json(path):
    value = json.loads(no_links(Path(path)).read_bytes())
    if not isinstance(value, dict):
        fail('PROJECT_SETUP_INVALID', 'Expected a JSON object')
    return value


def _private_root(project_id):
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
        return base / 'webPaperWriting' / 'connections' / project_id
    base = os.environ.get('XDG_STATE_HOME')
    if base:
        return Path(base).absolute() / 'webPaperWriting' / 'connections' / project_id
    return Path.home() / '.local/state/webPaperWriting/connections' / project_id


def _tool(command, roots=()):
    found = shutil.which(command)
    if found:
        return found
    for root in roots:
        base = Path(root)
        candidates = [base / 'bin' / command, base / 'bin/windows' / (command + '.exe')]
        candidates.extend(base.glob('bin/*/' + command))
        for candidate in candidates:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def toolchain_status(cfg=None, texlive_root=None):
    cfg = cfg or {}
    configured = cfg.get('toolchain', {}).get('texlive_root')
    roots = [root for root in (texlive_root, configured) if root]
    commands = {name: _tool(name, roots) for name in ('xelatex', 'bibtex', 'biber', 'latexmk', 'kpsewhich')}
    packages = {}
    if commands['kpsewhich']:
        for name in ('ctex.sty', 'FandolSong-Regular.otf'):
            try:
                result = subprocess.run([commands['kpsewhich'], name], capture_output=True,
                                        text=True, timeout=10, check=False)
                packages[name] = bool(result.returncode == 0 and result.stdout.strip())
            except (OSError, subprocess.TimeoutExpired):
                packages[name] = None
    return {
        'python': {'version': list(sys.version_info[:3]), 'supported': sys.version_info >= (3, 11)},
        'commands': commands,
        'chinese_packages': packages,
        'bilingual_build_prerequisites_found': bool(commands['xelatex'] and commands['bibtex']
                                                   and packages.get('ctex.sty')
                                                   and packages.get('FandolSong-Regular.otf')),
        'runtime_executable': _tool('webcodex'),
        'verification': 'local_executables_and_packages_only',
    }


def _draft(paper, project_id, private, connection_name, contract):
    from paper_studio import __version__
    logical = contract['logical_paths']
    work = logical['manuscript']
    writable = list(dict.fromkeys(contract['writable_scopes']))
    readonly = list(dict.fromkeys([*contract['readonly_scopes'], 'builds', logical['builds'], work + '/builds']))
    return {
        'schema_version': 1, 'software_id': 'webcodex-paper-studio',
        'extension_version': __version__, 'admission_profile': 'paper-editor.project.v1',
        'instance_id': project_id, 'client_id': project_id, 'project_id': project_id,
        'project_name': connection_name, 'project_root': str(paper),
        'allowed_roots': [str(paper)], 'writable_roots': writable,
        'readonly_roots': readonly,
        'manuscript_roots': [work] if work in writable else [], 'artifact_root': str(paper / 'builds'),
        'artifact_layout': 'project-builds-v1', 'state_root': str(private / 'state'),
        'server_url': 'http://127.0.0.1:18810',
        'native_project': 'agent:' + project_id + ':' + project_id,
        'native_artifact_project': 'agent:' + project_id + ':' + project_id + '-artifacts',
        'credentials': {role: str(private / (role + '-token')) for role in ('reader', 'writer', 'builder')},
        'chat_file_delivery': 'native', 'pdf_preview': {'allow_completed_builds': True},
        FIELD: {'schema': 'paper-studio.binding-lifecycle.v1', 'state': 'unbound',
                'generation': sha(encoded({'project_id': project_id, 'paper_root': str(paper)}))},
    }


def _connection_status(path, *, probe=False):
    from paper_studio.capabilities import describe_capabilities
    cfg = load_config(path)
    lifecycle = describe_binding(cfg)
    credentials_present = all(Path(cfg['credentials'][role]).is_file()
                              for role in ('reader', 'writer', 'builder'))
    result = {
        'config_path': str(path), 'project_id': cfg['project_id'],
        'paper_writing_root': cfg['project_root'], 'binding': lifecycle,
        'credentials_present': credentials_present,
        'status': 'local_configuration_verified' if credentials_present else 'draft_configuration',
        'writable_roots': cfg.get('writable_roots', []),
        'readonly_roots': cfg.get('readonly_roots', []),
        'drive': {'configured': bool(cfg.get('drive_desktop') or cfg.get('drive_folder_id')),
                  'transport': 'drive_desktop' if cfg.get('drive_desktop') else
                               'publisher' if cfg.get('drive_folder_id') else None,
                  'cloud_verified': False},
        'zotero': {'configured': bool(cfg.get('zotero_readonly') or cfg.get('zotero_backend')),
                   'verified': False},
        'available_tools': describe_capabilities(cfg)['available_tools'],
        'chat_verified': False,
    }
    if cfg.get("research_project"):
        from paper_studio.research.config import describe
        result["research_project"] = describe(cfg)
        if cfg["research_project"]["root"] == cfg["project_root"]:
            result["paper_writing_root"] = None
    from paper_studio.research.server_binding import describe as describe_server
    result["server_read"] = describe_server(cfg)
    from management.paper_codex_sessions import _public as describe_codex
    result["codex_sessions"] = describe_codex(cfg)
    if probe and credentials_present:
        try:
            from paper_studio.gateway.main import Gateway
            observed = Gateway(path).call('paper_runtime_status', {})
            result['runtime'] = {
                'native': observed.get('native'), 'provider': observed.get('provider'),
                'verification': 'fresh_runtime_discovery_only',
            }
        except Exception as error:
            result['runtime'] = {'status': 'unavailable', 'error_code': getattr(error, 'code', type(error).__name__)}
    return result, cfg



def _windows_host():
    return os.name == 'nt'


def _powershell_command(argv):
    return '& ' + ' '.join("'" + str(value).replace("'", "''") + "'" for value in argv)


def _wsl_text(raw):
    encoding = 'utf-16-le' if b'\x00' in raw else 'utf-8'
    return raw.decode(encoding, errors='replace').lstrip('\ufeff').strip()


def _wsl_inventory():
    executable = shutil.which('wsl.exe')
    if not executable:
        return None, []
    try:
        result = subprocess.run([executable, '--list', '--quiet'], capture_output=True, timeout=15)
        names = [line.strip() for line in _wsl_text(result.stdout).splitlines() if line.strip()]
        return executable, names if result.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired):
        return executable, []


def _wsl_path(executable, distribution, path):
    result = subprocess.run([executable, '--distribution', distribution, '--exec',
                             'wslpath', '-a', str(path)], capture_output=True, timeout=15)
    value = _wsl_text(result.stdout)
    if result.returncode or not value.startswith('/') or '\n' in value:
        fail('WSL_PATH_UNAVAILABLE', 'WSL could not map the selected Windows directory; choose a mounted directory on that host')
    return value


def _windows_gateway_preflight(project_root, project_id, paper_root=None, *,
                               connection_name=None, task=None,
                               gateway_distribution=None, gateway_executable=None):
    """Return a host-specific next step before creating path-bound metadata."""
    from paper_studio.drive.review_standard import describe as review_delivery
    root = no_links(Path(project_root))
    if not root.is_dir():
        fail('BOOTSTRAP_PROJECT_MISSING', 'The original project directory does not exist')
    if paper_root is None:
        modern, legacy = root / 'PaperWriting', root / 'PaperWrite'
        if modern.exists() and legacy.exists():
            fail('BOOTSTRAP_MAPPING_REQUIRED', 'Both PaperWriting and PaperWrite exist; specify --paper-root')
        paper = legacy if legacy.exists() else modern
    else:
        paper = no_links(Path(paper_root))
    result = {
        'status': 'gateway_host_preflight', 'project_id': project_id,
        'review_delivery': review_delivery(),
        'local_material_preparation_supported': True,
        'controlled_gateway_supported_on_current_host': False,
        'metadata_written': False, 'existing_workspace': paper.exists(),
        'windows_project_root': str(root), 'windows_paper_root': str(paper),
        'gateway_command': None,
    }
    executable, names = _wsl_inventory()
    result['available_wsl_distributions'] = names
    if not executable or not names:
        result['next_action'] = {
            'code': 'SELECT_POSIX_GATEWAY_HOST',
            'instruction': '先选择 WSL 2 或 Linux 作为受控写作和构建宿主。Windows 可用 --gateway-host local-materials 整理本机材料。',
            'command': ['wsl.exe', '--list', '--online'] if executable else ['wsl.exe', '--install'],
            'guide': 'https://learn.microsoft.com/windows/wsl/install',
        }
        return result
    selected = gateway_distribution or (names[0] if len(names) == 1 else None)
    if selected is None:
        result['next_action'] = {
            'code': 'SELECT_WSL_DISTRIBUTION',
            'instruction': '从已安装发行版中选择科研宿主，然后以 --gateway-distribution 指定它重新运行这条 setup。',
            'command': [executable, '--list', '--verbose'], 'choices': names,
        }
        return result
    if selected not in names:
        fail('WSL_DISTRIBUTION_UNAVAILABLE', 'Selected WSL distribution is absent from the current host inventory')
    mapped_root = _wsl_path(executable, selected, root)
    mapped_paper = _wsl_path(executable, selected, paper)
    result.update(gateway_distribution=selected, mapped_project_root=mapped_root,
                  mapped_paper_root=mapped_paper)
    if paper.exists():
        argv = [executable, '--distribution', selected, '--cd', mapped_root]
        result['next_action'] = {
            'code': 'EXISTING_WORKSPACE_HOST_REVIEW',
            'instruction': '该目录已有材料或稿件。请让 WSL 端 Codex 核对同一物理目录和原宿主路径记录，准备独立的 WSL 私有连接配置。已有 Windows 元数据需先审查显式宿主迁移或导入方案。',
            'command': argv, 'command_powershell': _powershell_command(argv),
            'codex_prompt': (
                f'请使用 web论文写作检查项目 {project_id} 的跨宿主接续。'
                f'Windows 科研根为 {root}，WSL 对应 {mapped_root}；'
                f'已有稿件目录为 {mapped_paper}。先核对物理目录、PROJECT、材料交接和历史来源。'
                '保持已有材料与冻结记录，按实际能力给出显式宿主迁移或材料导入方案，'
                '在 WSL 私有目录准备新的连接配置。遇到 Windows 绝对路径身份时先解决映射。'),
        }
        return result
    target = gateway_executable
    if target is None:
        try:
            found = subprocess.run(
                [executable, '--distribution', selected, '--exec', '/bin/sh', '-lc',
                 'command -v paper-project'], capture_output=True, timeout=15)
            target = _wsl_text(found.stdout) if found.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            target = None
    if target and (not isinstance(target, str) or not target.startswith('/') or '\n' in target):
        fail('INVALID_ARGUMENT', '--gateway-executable must be the absolute paper-project executable on the selected WSL host')
    if target is None:
        argv = [executable, '--distribution', selected, '--cd', mapped_root]
        result['next_action'] = {
            'code': 'INSTALL_ON_GATEWAY_HOST',
            'instruction': '在选定 WSL 宿主安装同一版本的 webPaperWriting，再从该宿主运行 setup。',
            'command': argv, 'command_powershell': _powershell_command(argv),
            'codex_prompt': (
                f'请在当前 WSL 宿主安装同一版本的 webPaperWriting，项目 {project_id} 位于 {mapped_root}。'
                f'使用 {mapped_paper} 作为唯一稿件根，先运行 paper-project setup，'
                '配置私有连接和所需构建机，最后给我 Chat 接管提示。'),
        }
        return result
    argv = [executable, '--distribution', selected, '--exec', target, 'setup',
            '--project-root', mapped_root, '--paper-root', mapped_paper, '--project-id', project_id]
    if connection_name:
        argv.extend(['--connection-name', connection_name])
    if task:
        argv.extend(['--task', task])
    result['next_action'] = {
        'code': 'RUN_SETUP_ON_GATEWAY_HOST',
        'instruction': '在已选定的 WSL 宿主执行 setup，让该宿主创建路径正确的稿件元数据和私有连接配置。',
        'command': argv, 'command_powershell': _powershell_command(argv),
    }
    return result


def _next_action(connection):
    if not connection or not connection['credentials_present']:
        return {
            'code': 'CONFIGURE_NATIVE_RUNTIME',
            'instruction': '先用兼容的 WebCodex 向导配置本机 Runner、项目注册和私有凭据，再填入这份私有连接配置。',
            'command': ['webcodex', 'environment', 'configure'],
            'guide': 'https://github.com/yyjeqhc/webcodex',
            'compatibility': 'Paper Studio Native adapter was verified against WebCodex 0.4.6; check current compatibility before choosing another runtime.',
        }
    if connection['binding']['state'] in {'unbound', 'legacy_fixed'}:
        return {'code': 'BIND_PROJECT', 'instruction': '将该连接重新绑定本篇稿件。',
                'command': ['paper-project', 'bind', '--connection-config', connection['config_path'], '--authorized']}
    return {
        'code': 'VERIFY_CHAT_CONNECTION',
        'instruction': '在 ChatGPT 添加并选中本项目 MCP 连接，发送接管提示，核对实际项目身份。',
        'chat_settings_url': 'https://chatgpt.com/#settings/Connectors',
        'tunnel_settings_url': 'https://platform.openai.com/settings/organization/tunnels',
    }


def _chat_prompt(name, project_id, task):
    return (f'启用 web论文写作，使用「{name}」连接，核对项目 {project_id}。'
            '读取 PROJECT.yaml、HANDOFF.md、PROJECT_STATE.json 和最新材料交接，'
            f'沿用作者已确认的决定和基稿。{CHAT_WRITING_GUIDANCE}回答需要文献依据的问题时，'
            '从 paper_project_context 的 project_literature 或本篇 HANDOFF.md 进入当前版本，按问题查知识卡并注明出处。'
            f'{task}。缺材料时，给我一段可直接发回本项目 Codex 的补料提示。'
            '核对服务器训练或数据时，从 paper_project_context.server_read 找到本工程目录，用 paper_read_files 读取 @server/jobs、日志和结果，并注明读取时间。'
            '改稿、构建和交付时携带当前 expected_config_revision；'
            '供人工审阅的成果按 paper_project_context.review_delivery 执行：论文、报告、方案和演示稿优先生成 PDF，图件生成高清 PNG，上传本工程 Drive 后核对实际文件身份。'
            '以“Google Drive 在线审阅”为题返回对应的 /view?usp=drivesdk 链接，编辑源作为补充。'
            'Drive 失败、不可用或作者无法预览时，按本连接权限使用 Chat 附件或备用预览。')


def setup(*, project_root, project_id, paper_root=None, connection_config=None,
          state_root=None, connection_name=None, target_venue=None,
          texlive_root=None, task='先核对材料与当前稿件，列出下一步写作任务',
          gateway_host='auto', gateway_distribution=None, gateway_executable=None,
          server_grant=None, codex_session_grant=None):
    if _windows_host() and (gateway_host != 'local-materials' or server_grant or codex_session_grant):
        preflight = _windows_gateway_preflight(
            project_root, project_id, paper_root, connection_name=connection_name, task=task,
            gateway_distribution=gateway_distribution, gateway_executable=gateway_executable)
        if server_grant:
            preflight['server_binding'] = {
                'status': 'pending_registered_gateway_host', 'configuration_written': False,
                'grant_source': str(server_grant),
                'instruction': '请让项目 Codex 将私有服务器授权文件映射到原 WSL 或 Linux 宿主，再用 --server-grant 完成 setup。'}
        if codex_session_grant:
            preflight['codex_binding'] = {
                'status': 'pending_registered_gateway_host', 'configuration_written': False,
                'grant_source': str(codex_session_grant),
                'instruction': '请在本项目原 WSL 宿主使用私有会话登记文件完成 --codex-session-grant 接入。'}
            command = preflight.get('next_action', {}).get('command')
            if command and 'setup' in command and preflight.get('gateway_distribution'):
                from management.paper_review_display_cli import _unc_configuration, _distribution
                try:
                    _distribution(codex_session_grant, preflight['gateway_distribution'], [preflight['gateway_distribution']])
                except ValueError as error:
                    fail('CODEX_GATEWAY_OWNER_MISMATCH', str(error))
                mapped = _unc_configuration(codex_session_grant) or _wsl_path(command[0], preflight['gateway_distribution'], codex_session_grant)
                command.extend(['--codex-session-grant', mapped])
                preflight['next_action']['command_powershell'] = _powershell_command(command)
        return preflight
    root = no_links(Path(project_root))
    name = connection_name or project_id
    if not isinstance(name, str) or not 1 <= len(name) <= 160 or any(ord(c) < 32 for c in name):
        fail('INVALID_ARGUMENT', 'Connection display name must be bounded printable text')
    # Check a supplied connection before any material initialization.
    supplied = load_config(connection_config) if connection_config else None
    if supplied:
        if supplied.get('projects') or supplied.get('_projects'):
            fail('BINDING_MULTI_PROJECT', 'Use a dedicated single-paper connection for project lifecycle management')
        if supplied['project_id'] != project_id:
            fail('PROJECT_DENIED', 'Connection selects a different project')
        if paper_root and str(no_links(Path(paper_root))) != supplied['project_root']:
            fail('PROJECT_DENIED', 'Connection selects a different writing root')
        paper_root = supplied['project_root']
    if server_grant:
        from management.paper_server_read import read_grant
        rows = [supplied, *supplied.get('_projects', [])] if supplied else []
        read_grant(server_grant, project_id, [*rows, {'project_root': str(root)}])
    if codex_session_grant:
        from management.paper_codex_sessions import read_grant as read_session_grant
        rows = [supplied, *supplied.get('_projects', [])] if supplied else []
        read_session_grant(codex_session_grant, project_id, [*rows, {'project_root': str(root)}])
    initialized = initialize(str(root), project_id, paper_root=paper_root,
                             project_name=name, target_venue=target_venue)
    paper = Path(initialized['paper_writing_root'])
    setup_path = paper / SETUP_FILE
    previous = _read_json(setup_path) if setup_path.exists() else None
    if previous and (previous.get('schema') != SCHEMA or previous.get('project_id') != project_id
                     or previous.get('paper_writing_root') != str(paper)):
        fail('PROJECT_SETUP_CONFLICT', 'Existing setup belongs to a different paper')
    config_path = Path(connection_config) if connection_config else (
        Path(previous['connection_config']) if previous else
        no_links(Path(state_root) if state_root else _private_root(project_id)) / 'connection.json')
    config_path = no_links(config_path)
    draft_created = False
    if not config_path.exists():
        private = config_path.parent
        if private.is_relative_to(paper) or paper.is_relative_to(private):
            fail('PRIVATE_STATE_OVERLAP', 'Private connection state must be outside the writing workspace')
        private.mkdir(parents=True, exist_ok=True, mode=0o700)
        contract = _project_metadata(paper / initialized['contract_path'])
        _write_new(config_path, _draft(paper, project_id, private, name, contract))
        os.chmod(config_path, 0o600)
        draft_created = True
    if server_grant:
        from management.paper_server_read import server_bind
        server_bind(connection_config=str(config_path), project_id=project_id, grant=server_grant)
    codex_registration = None
    if codex_session_grant:
        from management.paper_codex_sessions import codex_bind
        codex_registration = codex_bind(connection_config=str(config_path), project_id=project_id,
                                        grant=codex_session_grant, discover=True)
    connection, cfg = _connection_status(config_path)
    if cfg['project_id'] != project_id or cfg['project_root'] != str(paper):
        fail('PROJECT_DENIED', 'Existing setup configuration selects a different paper')
    if codex_registration is None:
        if cfg.get('codex_sessions'):
            from management.paper_codex_sessions import codex_status
            codex_registration = codex_status(connection_config=str(config_path), project_id=project_id)
        else:
            codex_registration = {
                'status': 'codex_binding_not_configured', 'configuration_written': False,
                'instruction': '请让本地项目 Codex 一次核对实际 App 项目、原 Chat 连接与主会话，登记到本工程的私有连接。已有同工程登记时沿用；多个候选只选择一次。',
                'prompt': '调用 web论文写作，为本工程登记已核的 Chat 连接与 Codex 主会话。复用已有同工程宿主和主编号，歧义时给我一次选择；之后让我在 Chat 自然语言委托本工程 Codex。'}
    record = {'schema': SCHEMA, 'project_id': project_id, 'project_root': str(root),
              'paper_writing_root': str(paper), 'connection_name': name,
              'connection_config': str(config_path), 'task': task}
    if previous and previous != record:
        fail('PROJECT_SETUP_CONFLICT', 'Existing setup options changed; choose the registered connection or update explicitly')
    if not previous:
        _write_new(setup_path, record)
    from paper_studio.drive.review_standard import describe as review_delivery
    return {
        'review_delivery': review_delivery(),
        'status': 'local_setup_prepared', 'project_id': project_id,
        'paper_writing_root': str(paper), 'setup_path': str(setup_path),
        'initialization': initialized, 'connection': connection,
        'codex_registration': codex_registration,
        'private_draft_created': draft_created,
        'build_locations': {
            'runtime_output_root': cfg['artifact_root'],
            'declared_historical_builds': str(paper / _project_metadata(paper / initialized['contract_path'])['logical_paths']['builds']),
            'historical_builds_readonly': True,
        },
        'gateway_command': None if _windows_host() else ['paper-gateway', '--config', str(config_path)],
        'controlled_gateway_supported_on_current_host': not _windows_host(),
        'toolchain': toolchain_status(cfg, texlive_root),
        'next_action': (_windows_gateway_preflight(
            root, project_id, paper, connection_name=name, task=task,
            gateway_distribution=gateway_distribution, gateway_executable=gateway_executable)['next_action']
            if _windows_host() else _next_action(connection)),
        'chat_prompt': _chat_prompt(name, project_id, task),
        'online_verified': False, 'scientific_acceptance': 'not_assessed',
    }


def status(*, paper_root=None, connection_config=None, probe=False, texlive_root=None,
           gateway_distribution=None, gateway_executable=None):
    from paper_studio.drive.review_standard import describe as review_delivery
    record = None
    if paper_root:
        record = _read_json(no_links(Path(paper_root)) / SETUP_FILE)
        connection_config = connection_config or record['connection_config']
    if not connection_config:
        fail('INVALID_ARGUMENT', 'Use --paper-root or --connection-config')
    connection, cfg = _connection_status(no_links(Path(connection_config)), probe=probe)
    if record and (record['project_id'] != cfg['project_id'] or record['paper_writing_root'] != cfg['project_root']):
        fail('PROJECT_DENIED', 'Setup and current connection identities disagree')
    if cfg.get("research_project", {}).get("root") == cfg["project_root"]:
        from management.paper_research_project import _prompt
        return {
            "review_delivery": review_delivery(),
            "connection": connection, "toolchain": toolchain_status(cfg, texlive_root),
            "controlled_gateway_supported_on_current_host": not _windows_host(),
            "next_action": _next_action(connection),
            "chat_prompt": _prompt(cfg.get("project_name") or cfg["project_id"], cfg["project_id"], standalone=True),
        }
    return {
        'review_delivery': review_delivery(),
        'connection': connection, 'toolchain': toolchain_status(cfg, texlive_root),
        'controlled_gateway_supported_on_current_host': not _windows_host(),
        'next_action': (_windows_gateway_preflight(
            record['project_root'] if record else cfg['project_root'], cfg['project_id'], cfg['project_root'],
            gateway_distribution=gateway_distribution, gateway_executable=gateway_executable)['next_action']
            if _windows_host() else _next_action(connection)),
        'chat_prompt': _chat_prompt(record['connection_name'] if record else cfg['project_id'],
                                    cfg['project_id'], record['task'] if record else '先核对当前稿件和待办'),
    }


def _idle(cfg):
    from paper_studio.research.jobs import guard_idle
    guard_idle(cfg)
    from management.paper_instance_registry import activity_snapshot
    from paper_studio.drive.sync_tasks import active_tasks
    observed = activity_snapshot(cfg)
    if observed['active_count'] or observed['unknown_records'] or active_tasks(cfg):
        fail('BINDING_BUSY', 'Build or synchronization work is active or requires recovery')


def change_binding(config_path, state, *, operation_id, authorized=False, expected_revision=None):
    if not authorized:
        fail('AUTHORIZATION_REQUIRED', 'Binding changes require --authorized')
    from management import paper_deploy as dep
    from paper_studio.security.policy import locked
    config_path = no_links(Path(config_path))
    cfg = load_config(config_path)
    if cfg.get('projects') or cfg.get('_projects'):
        fail('BINDING_MULTI_PROJECT', 'Use a dedicated single-paper connection')
    operation_id = operation_id or ('binding-' + uuid.uuid4().hex)
    # Validate the operation name before constructing any filesystem path.
    candidate = transition(cfg, state, operation_id)
    with locked(cfg, 'routing'):
        with locked(cfg, 'build'):
            current = load_config(config_path)
            if current['_config_revision'] != cfg['_config_revision']:
                fail('CONFIG_CHANGED', 'Connection changed before the operation acquired its lock')
            if expected_revision and expected_revision != current['_config_revision']:
                fail('CONFIG_CHANGED', 'Connection differs from the expected configuration revision')
            record_path = Path(current['state_root']) / 'binding-operations' / (operation_id + '.json')
            resume_record = None
            if record_path.exists():
                record = _read_json(record_path)
                if record.get('state') != state or record.get('config_path') != str(config_path):
                    fail('OPERATION_CONFLICT', 'Operation ID belongs to a different binding transition')
                if record.get('after_sha256') == current['_config_revision']:
                    record['status'] = 'applied'
                    dep._record(record_path, record)
                    return {'status': 'already_applied', 'record': str(record_path),
                            'binding': describe_binding(current)}
                if (record.get('status') in {'prepared', 'failed'}
                        and record.get('before_sha256') == current['_config_revision']
                        and record.get('after_sha256') == sha(encoded(candidate))):
                    backup_path = no_links(Path(record.get('backup', '')))
                    if backup_path != record_path.with_suffix('.before') or sha(backup_path.read_bytes()) != current['_config_revision']:
                        fail('BINDING_BACKUP_CHANGED', 'Binding recovery backup differs from its original revision')
                    resume_record = record
                else:
                    fail('OPERATION_CONFLICT', 'Operation ID belongs to another or changed binding transition')
            value = validate(current)
            if value and value['state'] == state:
                return {'status': 'already_' + state, 'binding': describe_binding(current)}
            _idle(current)
            before = config_path.read_bytes()
            after = encoded(candidate)
            directory = record_path.parent
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            backup = directory / (operation_id + '.before')
            if resume_record is None:
                dep._private_write(backup, before)
            record = {'schema': 'paper-studio.binding-operation.v1',
                      'state': state, 'before_sha256': sha(before), 'after_sha256': sha(after),
                      'config_path': str(config_path), 'backup': str(backup), 'status': 'prepared'}
            if resume_record is None:
                dep._private_write(record_path, encoded(record))
            else:
                dep._record(record_path, record)
            try:
                if config_path.read_bytes() != before:
                    fail('CONFIG_CHANGED', 'Connection changed before the configuration write')
                dep._write(config_path, after, config_path.stat().st_mode & 0o777)
                verified = load_config(config_path)
                if verified['_config_revision'] != sha(after):
                    fail('BINDING_READBACK_FAILED', 'Connection readback does not match the transition')
                record['status'] = 'applied'
                dep._record(record_path, record)
            except Exception:
                if config_path.read_bytes() == after:
                    dep._write(config_path, before, config_path.stat().st_mode & 0o777)
                record['status'] = 'failed'
                dep._record(record_path, record)
                raise
    return {'status': state, 'record': str(record_path), 'binding': describe_binding(verified)}


def switch_project(profile_path, project_id, *, operation_id, authorized=False, host=None):
    if not authorized:
        fail('AUTHORIZATION_REQUIRED', 'Project switching requires --authorized')
    from paper_studio.binding import transaction as tx
    profile = tx.load_profile(profile_path)
    if not isinstance(operation_id, str) or not tx.LABEL.fullmatch(operation_id):
        fail('INVALID_ARGUMENT', 'A bounded operation ID is required')
    existing_record = Path(profile['backup_root']) / operation_id / 'binding.json'
    if existing_record.exists():
        record = _read_json(existing_record)
        if (record.get('schema') != tx.RECORD or record.get('profile_path') != str(profile_path)
                or record.get('plan', {}).get('project_id') != project_id):
            fail('OPERATION_CONFLICT', 'Existing operation belongs to another project switch')
        config_row = next((row for row in record.get('files', [])
                           if row.get('path') == profile['config_path']), None)
        current = load_config(profile['config_path'])
        if (record.get('status') == 'applied' and config_row
                and current['_config_revision'] == config_row['after_sha256']):
            return {'status': 'already_applied', 'record': str(existing_record),
                    'project_id': current['project_id'], 'verification': 'local_transaction_receipt'}
        fail('BINDING_RECOVERY_REQUIRED', 'Inspect the existing transaction and use paper-rebind recover before retrying')
    plan, _, _, _, _ = tx.compute(profile, project_id, operation_id)
    plan_path = Path(profile['backup_root']) / (operation_id + '.plan.json')
    plan_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if plan_path.exists():
        if _read_json(plan_path) != plan:
            fail('PLAN_STALE', 'Existing switch plan differs; inspect its operation before retrying')
    else:
        _write_new(plan_path, plan)
    return tx.apply(profile_path, plan_path, authorized=True, host=host)


def main(argv=None):
    if _windows_host() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    desktop = sub.add_parser('codex-desktop-defaults', help='管理本用户今后接入工程的桌面会话委托偏好')
    flag = desktop.add_mutually_exclusive_group()
    flag.add_argument('--enable', action='store_true')
    flag.add_argument('--disable', action='store_true')
    init = sub.add_parser('setup', help='准备材料工作区、私有配置草案和下一步连接指导')
    init.add_argument('--project-root', required=True)
    init.add_argument('--project-id', required=True)
    init.add_argument('--paper-root')
    init.add_argument('--connection-config')
    init.add_argument('--state-root')
    init.add_argument('--connection-name')
    init.add_argument('--target-venue')
    init.add_argument('--texlive-root')
    init.add_argument('--task', default='先核对材料与当前稿件，列出下一步写作任务')
    init.add_argument('--server-grant', help='从本机私有 JSON 登记本工程只读 SSH 范围')
    init.add_argument('--codex-session-grant', help='登记本工程已核 Codex App 项目与主会话，歧义时返回一次性选择')
    init.add_argument('--gateway-host', choices=('auto', 'wsl', 'local-materials'), default='auto',
                      help='Windows defaults to WSL preflight; local-materials prepares native material metadata')
    init.add_argument('--gateway-distribution', help='Explicit installed WSL distribution for the Gateway')
    init.add_argument('--gateway-executable', help='Absolute installed paper-project executable on that WSL host')
    research = sub.add_parser('research-setup', help='显式授权科研工程根，准备独立或现有连接的分析范围')
    research.add_argument('--project-root', required=True)
    research.add_argument('--project-id', required=True)
    research.add_argument('--connection-config')
    research.add_argument('--state-root')
    research.add_argument('--connection-name')
    research.add_argument('--writable-root', dest='writable_roots', action='append')
    research.add_argument('--readonly-root', dest='readonly_roots', action='append')
    research.add_argument('--recipe', dest='recipes', action='append',
                          help='Local trusted recipe NAME=project/relative/script.py')
    research.add_argument('--read-only', action='store_true', help='Expose research reads without a writable scope')
    research.add_argument('--admit-tool', dest='admit_tools', action='append',
                          help='Explicitly add a named research tool to an existing restricted ceiling')
    research.add_argument('--authorized', action='store_true')
    research.add_argument('--expected-config-revision')
    research.add_argument('--gateway-distribution', help='Explicit installed WSL distribution for research operations')
    research.add_argument('--gateway-executable', help='Absolute paper-project executable on the selected WSL host')
    inspect = sub.add_parser('status', help='读取当前接入进度；--probe 实读已配置运行服务')
    inspect.add_argument('--paper-root')
    inspect.add_argument('--connection-config')
    inspect.add_argument('--texlive-root')
    inspect.add_argument('--probe', action='store_true')
    inspect.add_argument('--gateway-distribution')
    inspect.add_argument('--gateway-executable')
    chat = sub.add_parser('chat-target', help='查看或登记本项目在 Codex App 中使用的普通 ChatGPT 会话')
    chat.add_argument('--paper-root', required=True)
    chat.add_argument('--connection-config')
    chat.add_argument('--thread-id')
    chat.add_argument('--title')
    chat.add_argument('--expected-thread-id')
    chat.add_argument('--clear', action='store_true')
    server = sub.add_parser('server-bind', help='查看、登记或解绑本项目的私有只读服务器范围')
    server.add_argument('--connection-config', required=True)
    server.add_argument('--project-id', required=True)
    server_source = server.add_mutually_exclusive_group()
    server_source.add_argument('--grant', help='位于项目材料外的本机私有服务器授权 JSON')
    server_source.add_argument('--clear', action='store_true')
    server.add_argument('--expected-config-revision')
    for action in ('codex-bind', 'codex-status'):
        command = sub.add_parser(action, help='登记、发现或查询本工程的 Codex 主会话')
        source = command.add_mutually_exclusive_group(required=True)
        source.add_argument('--connection-config')
        source.add_argument('--profile', help='本工程已生效的 instance profile，保存主会话到切换目录')
        command.add_argument('--project-id', required=True)
        command.add_argument('--gateway-distribution', help='已有 WSL Gateway 宿主')
        if action == 'codex-bind':
            command.add_argument('--desktop-queue', choices=('use_current_desktop_profile', 'off'),
                                 help='登记本工程今后明确委托可选的桌面队列权限，需要当前修订')
            command.add_argument('--grant', help='位于项目材料外的本机私有 Codex 会话 JSON')
            command.add_argument('--clear', action='store_true')
            target = command.add_mutually_exclusive_group()
            target.add_argument('--thread-id', help='从本工程实际会话目录选定的主会话编号')
            target.add_argument('--title', help='本工程内已核的完整主会话标题')
            command.add_argument('--discover', action='store_true', help='核对本工程实际目录并持久登记唯一主会话')
            command.add_argument('--expected-config-revision')
        else:
            command.add_argument('--probe', action='store_true', help='查询实际项目会话目录；不会发送消息')
    for action, label in (('codex-recover', '接续本工程已授权且确定尚未送达的原请求'),
                          ('codex-authorize-desktop', '仅允许指定原请求按已登记的桌面主会话权限投递')):
        command = sub.add_parser(action, help=label)
        command.add_argument('--connection-config', required=True)
        command.add_argument('--project-id', required=True)
        command.add_argument('--gateway-distribution')
        if action == 'codex-authorize-desktop':
            command.add_argument('--request-id', required=True)
            command.add_argument('--expected-config-revision', required=True)
            command.add_argument('--use-current-desktop-permissions', required=True, action='store_true')
    for action in ('bind', 'unbind', 'rebind'):
        command = sub.add_parser(action)
        command.add_argument('--connection-config')
        command.add_argument('--profile')
        command.add_argument('--project-id')
        command.add_argument('--operation-id')
        command.add_argument('--expected-config-revision')
        command.add_argument('--authorized', action='store_true')
    args = vars(parser.parse_args(argv))
    action = args.pop('action')
    try:
        if action == 'chat-target':
            from management.paper_chat_target import dispatch
            forwarded = dispatch(list(sys.argv[1:] if argv is None else argv))
            if forwarded is not None:
                return forwarded
        if action == 'codex-desktop-defaults':
            from management.paper_codex_defaults import set_defaults
            result = set_defaults(True if args['enable'] else False if args['disable'] else None)
        elif action in {'codex-bind', 'codex-status', 'codex-recover', 'codex-authorize-desktop'}:
            from management.paper_codex_sessions import dispatch, codex_bind, codex_status, codex_recover, codex_authorize_desktop
            forwarded = dispatch(list(sys.argv[1:] if argv is None else argv))
            if forwarded is not None:
                return forwarded
            operations = {'codex-bind': codex_bind, 'codex-status': codex_status,
                          'codex-recover': codex_recover, 'codex-authorize-desktop': codex_authorize_desktop}
            result = operations[action](**args)
        elif action == 'setup':
            result = setup(**args)
        elif action == 'research-setup':
            from management.paper_research_project import research_setup
            result = research_setup(**args)
        elif action == 'status':
            result = status(**args)
        elif action == 'chat-target':
            from management.paper_chat_target import chat_target
            result = chat_target(**args)
        elif action == 'server-bind':
            from management.paper_server_read import server_bind
            result = server_bind(**args)
        elif args['profile']:
            if action == 'unbind' or not args['project_id']:
                fail('INVALID_ARGUMENT', 'Use --connection-config for unbind; profile binding requires --project-id')
            result = switch_project(args['profile'], args['project_id'],
                                    operation_id=args['operation_id'] or ('switch-' + uuid.uuid4().hex),
                                    authorized=args['authorized'])
        else:
            if not args['connection_config'] or action == 'rebind' or args['project_id']:
                fail('INVALID_ARGUMENT', 'Use --connection-config for current-paper bind/unbind, or --profile and --project-id for a project switch')
            result = change_binding(args['connection_config'], 'unbound' if action == 'unbind' else 'bound',
                                    operation_id=args['operation_id'], authorized=args['authorized'],
                                    expected_revision=args['expected_config_revision'])
        print(json.dumps({'ok': True, 'result': result}, ensure_ascii=False))
        return 0
    except Exception as error:
        print(json.dumps({'ok': False, 'error': {
            'code': getattr(error, 'code', type(error).__name__),
            'message': error.message if hasattr(error, 'message') else
                       'Operation failed; inspect the selected local input and its permissions',
        }}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
