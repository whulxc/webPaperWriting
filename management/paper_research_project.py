"""Explicit local onboarding for scientific project root analysis."""
from __future__ import annotations

from copy import deepcopy
import re
import os
from pathlib import Path
import uuid

from paper_studio.binding.lifecycle import FIELD, describe_binding
from paper_studio.research.config import (
    DEFAULT_READONLY_ROOTS, DEFAULT_WRITABLE_ROOTS, PROFILE, describe, validate_config,
)
from paper_studio.security.policy import encoded, fail, load_config, locked, no_links, relpath, safe_read, sha


def _project_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        fail("CONFIG_INVALID", "Invalid research project identity")


def _binding(cfg, root, writable_roots, readonly_roots, recipes):
    previous = cfg.get("research_project")
    if previous and previous["root"] != str(root):
        fail("PROJECT_DENIED", "Existing research binding selects another root")
    papers = [*(previous["paper_roots"] if previous else []), "PaperWriting", "PaperWrite"]
    paper = Path(cfg["project_root"])
    if paper != root:
        if not paper.is_relative_to(root):
            fail("PROJECT_DENIED", "Selected paper workspace is outside the research root")
        papers.append(paper.relative_to(root).as_posix())
    papers = list(dict.fromkeys(papers))
    writable = (list(writable_roots) if writable_roots is not None else
                list(previous["writable_roots"]) if previous else list(DEFAULT_WRITABLE_ROOTS))
    readonly = (list(readonly_roots) if readonly_roots is not None else
                list(previous["readonly_roots"]) if previous else list(DEFAULT_READONLY_ROOTS))
    value = {
        "root": str(root), "writable_roots": writable,
        "readonly_roots": list(dict.fromkeys([*readonly, *papers])), "paper_roots": papers,
    }
    configured = deepcopy(previous.get("recipes", {})) if previous else {}
    if recipes:
        names = set()
        for declaration in recipes:
            if not isinstance(declaration, str) or declaration.count("=") != 1:
                fail("INVALID_ARGUMENT", "Use --recipe NAME=project/relative/script.py")
            name, relative = declaration.split("=", 1)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name) or name in names:
                fail("INVALID_ARGUMENT", "Research recipe names must be unique and bounded")
            names.add(name)
            relpath(relative)
            if not relative.endswith(".py"):
                fail("INVALID_ARGUMENT", "Research recipes require a Python source")
            configured[name] = {"script": relative, "sha256": sha(safe_read(root, relative, 1024 * 1024))}
    if configured:
        value["recipes"] = configured
    validate_config({**cfg, "research_project": value})
    return value


def _admission(cfg, requested):
    if requested is None:
        return cfg.get("admitted_tools")
    from paper_studio.capabilities import RESEARCH_TOOLS
    if (not isinstance(requested, list) or len(requested) != len(set(requested))
            or any(name not in RESEARCH_TOOLS for name in requested)):
        fail("INVALID_ARGUMENT", "--admit-tool must select unique installed research tools")
    current = cfg.get("admitted_tools")
    return sorted(set(current) | set(requested)) if current is not None else None


def _draft(root, project_id, private, connection_name):
    from paper_studio import __version__
    return {
        "schema_version": 1, "software_id": "webcodex-paper-studio", "extension_version": __version__,
        "admission_profile": PROFILE, "instance_id": project_id, "client_id": project_id,
        "project_id": project_id, "project_name": connection_name, "project_root": str(root),
        "allowed_roots": [str(root)], "writable_roots": [], "readonly_roots": [],
        "artifact_root": str(private / "artifacts"), "state_root": str(private / "state"),
        "server_url": "http://127.0.0.1:18810",
        "native_project": "agent:" + project_id + ":" + project_id,
        "native_artifact_project": "agent:" + project_id + ":" + project_id + "-artifacts",
        "credentials": {role: str(private / (role + "-token")) for role in ("reader", "writer", "builder")},
        FIELD: {
            "schema": "paper-studio.binding-lifecycle.v1", "state": "unbound",
            "generation": sha(encoded({"project_id": project_id, "research_root": str(root)})),
        },
    }


def _prompt(name, project_id, *, standalone):
    literature_entry = (
        "用 research_read 查本工程已建库的 research-analysis/literature/CURRENT.json。"
        if standalone else "文献入口见 paper_project_context 的 project_literature 或本篇 HANDOFF.md。"
    )
    return (
        f"启用科研工程分析，使用「{name}」连接，核对项目 {project_id}、科研根与当前绑定版本。"
        "先按问题定位代码、配置和数据，分页读取；大型数据在本机分析，只取摘要与产物索引。"
        "读取作者已确认的工程规则和最新交接。方法设计或审查需要文献依据时，从当前项目知识库查卡和原页。"
        f"{literature_entry}把分析交回本项目的已授权审阅目录。"
        "修改文件与提交分析作业时携带当前 "
        "expected_config_revision 及输入修订。涉及本工程论文时沿原 paper-editor 入口。"
    )


def _windows_preflight(root, project_id, *, connection_config=None, state_root=None,
                       connection_name=None, writable_roots=None, readonly_roots=None,
                       recipes=None, authorized=False, expected_config_revision=None,
                       read_only=False, admit_tools=None, gateway_distribution=None,
                       gateway_executable=None):
    """Map one request to WSL before creating any path-bound local state."""
    from management.paper_project import _powershell_command, _wsl_inventory, _wsl_path, _wsl_text
    import subprocess

    result = {
        "status": "research_gateway_host_preflight", "project_id": project_id,
        "windows_project_root": str(root), "metadata_written": False,
        "controlled_gateway_supported_on_current_host": False,
        "requested_options": {
            "connection_config": connection_config, "state_root": state_root,
            "connection_name": connection_name, "writable_roots": writable_roots,
            "readonly_roots": readonly_roots, "recipes": recipes, "authorized": authorized,
            "expected_config_revision": expected_config_revision,
            "read_only": read_only, "admit_tools": admit_tools,
        },
    }
    executable, names = _wsl_inventory()
    result["available_wsl_distributions"] = names
    if not executable or not names:
        result["next_action"] = {
            "code": "SELECT_POSIX_GATEWAY_HOST",
            "instruction": "科研工程分析需要 WSL 2 或 Linux 宿主。先准备该宿主，再运行 research-setup。",
            "command": [executable, "--list", "--online"] if executable else ["wsl.exe", "--install"],
            "guide": "https://learn.microsoft.com/windows/wsl/install",
        }
        return result
    selected = gateway_distribution or (names[0] if len(names) == 1 else None)
    if selected is None:
        result["next_action"] = {
            "code": "SELECT_WSL_DISTRIBUTION", "choices": names,
            "instruction": "从已安装发行版中选择科研宿主，以 --gateway-distribution 指定后重试。",
            "command": [executable, "--list", "--verbose"],
        }
        return result
    if selected not in names:
        fail("WSL_DISTRIBUTION_UNAVAILABLE", "Selected WSL distribution is absent from the host inventory")
    mapped_root = _wsl_path(executable, selected, root)
    result.update(gateway_distribution=selected, mapped_project_root=mapped_root)
    paths = {}
    for flag, value in (("--connection-config", connection_config), ("--state-root", state_root)):
        if value is not None:
            paths[flag] = _wsl_path(executable, selected, no_links(Path(value)))
    target = gateway_executable
    if target is None:
        try:
            found = subprocess.run(
                [executable, "--distribution", selected, "--exec", "/bin/sh", "-lc",
                 "command -v paper-project"], capture_output=True, timeout=15)
            target = (_wsl_text(found.stdout) or None) if found.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            target = None
    if target and (not isinstance(target, str) or not target.startswith("/") or any(ord(char) < 32 for char in target)):
        fail("INVALID_ARGUMENT", "--gateway-executable requires an absolute executable path on WSL")
    if target is None:
        result["next_action"] = {
            "code": "INSTALL_ON_GATEWAY_HOST",
            "instruction": "在选定 WSL 安装同一版本的 webPaperWriting，再运行当前 research-setup 请求。",
            "command": [executable, "--distribution", selected, "--cd", mapped_root],
            "codex_prompt": (
                f"请在当前 WSL 安装同一版本 webPaperWriting，核对科研根 {mapped_root}，"
                "按本次 requested_options 保留研究读写范围和可信配方，执行 paper-project research-setup，"
                "私有连接状态使用所选 WSL 可访问且在工程外的路径。"
            ),
        }
        return result
    argv = [executable, "--distribution", selected, "--exec", target, "research-setup",
            "--project-root", mapped_root, "--project-id", project_id]
    for flag, mapped in paths.items():
        argv.extend([flag, mapped])
    for flag, value in (("--connection-name", connection_name),
                        ("--expected-config-revision", expected_config_revision)):
        if value is not None:
            argv.extend([flag, value])
    for flag, values in (("--writable-root", writable_roots), ("--readonly-root", readonly_roots),
                         ("--recipe", recipes), ("--admit-tool", admit_tools)):
        for value in values or []:
            argv.extend([flag, value])
    if authorized:
        argv.append("--authorized")
    if read_only:
        argv.append("--read-only")
    if connection_config is not None:
        from management.paper_project import _read_json
        current = _read_json(connection_config)
        root_paths = [current.get(key) for key in ("project_root", "state_root", "artifact_root")]
        root_paths.append(current.get("research_project", {}).get("root"))
        if any(value is not None and (not isinstance(value, str) or not value.startswith("/"))
               for value in root_paths):
            result["next_action"] = {
                "code": "EXISTING_CONNECTION_HOST_REVIEW",
                "instruction": "现有连接配置使用其他宿主的绝对路径。先在选定 WSL 核对同一工程及私有配置的显式迁移，再执行登记。",
                "command": [executable, "--distribution", selected, "--cd", mapped_root],
                "research_setup_after_review": argv,
                "command_powershell_after_review": _powershell_command(argv),
            }
            return result
    result["next_action"] = {
        "code": "RUN_RESEARCH_SETUP_ON_GATEWAY_HOST",
        "instruction": "在选定 WSL 执行此命令，创建 Linux 路径的科研连接配置。",
        "command": argv, "command_powershell": _powershell_command(argv),
    }
    return result


def _result(path, cfg, created, status):
    name = cfg.get("project_name") or cfg["project_id"]
    return {
        "status": status, "project_id": cfg["project_id"], "config_path": str(path),
        "research_project": describe(cfg), "binding": describe_binding(cfg),
        "private_draft_created": created,
        "paper_workspace_created": False, "online_verified": False,
        "gateway_command": ["paper-gateway", "--config", str(path)] if os.name != "nt" else None,
        "controlled_gateway_supported_on_current_host": os.name != "nt",
        "chat_prompt": _prompt(name, cfg["project_id"], standalone=cfg.get("admission_profile") == "research-project.v1"),
        "next_action": (
            {"code": "BIND_EXISTING_CONNECTION",
             "instruction": "核对当前本机运行端和授权后，用 paper-project bind 绑定这份科研连接配置。"}
            if describe_binding(cfg)["state"] == "unbound" else
            {"code": "REFRESH_PROJECT_CONTEXT",
             "instruction": "在当前连接重新读取 paper_capabilities，核对科研根及最新配置修订。"}
        ),
    }


def research_setup(*, project_root, project_id, connection_config=None, state_root=None,
                   connection_name=None, writable_roots=None, readonly_roots=None,
                   recipes=None, authorized=False, expected_config_revision=None,
                   read_only=False, admit_tools=None, gateway_distribution=None,
                   gateway_executable=None):
    """Create a standalone draft or explicitly extend the selected paper config."""
    from management.paper_project import _idle, _private_root, _write_new, _windows_host
    from management import paper_deploy as dep

    if read_only:
        if writable_roots:
            fail("INVALID_ARGUMENT", "--read-only cannot be combined with a writable scope")
        writable_roots = []
    _project_id(project_id)
    root = no_links(Path(project_root))
    if not root.is_dir():
        fail("PROJECT_SETUP_INVALID", "Research project directory does not exist")
    if _windows_host():
        return _windows_preflight(
            root, project_id, connection_config=connection_config, state_root=state_root,
            connection_name=connection_name, writable_roots=writable_roots,
            readonly_roots=readonly_roots, recipes=recipes, authorized=authorized,
            expected_config_revision=expected_config_revision, read_only=read_only,
            admit_tools=admit_tools, gateway_distribution=gateway_distribution,
            gateway_executable=gateway_executable)
    name = connection_name or project_id
    if not isinstance(name, str) or not 1 <= len(name) <= 160 or any(ord(c) < 32 for c in name):
        fail("INVALID_ARGUMENT", "Connection name must be bounded printable text")
    supplied = connection_config is not None
    if supplied:
        path = no_links(Path(connection_config))
        cfg = load_config(path)
    else:
        private = no_links(Path(state_root) if state_root else _private_root(project_id) / "research")
        if private.is_relative_to(root) or root.is_relative_to(private):
            fail("PRIVATE_STATE_OVERLAP", "Research connection state must be outside the project")
        path = private / "research-connection.json"
        if path.exists():
            cfg = load_config(path)
        else:
            cfg = _draft(root, project_id, private, name)
            cfg["_config_path"] = str(path)
            _admission(cfg, admit_tools)
            cfg["research_project"] = _binding(cfg, root, writable_roots, readonly_roots, recipes)
            # Validate the complete draft before persisting any local configuration.
            from paper_studio.security.policy import resolve_projects
            resolve_projects(cfg)
            private.mkdir(parents=True, exist_ok=True, mode=0o700)
            _write_new(path, {key: value for key, value in cfg.items() if not key.startswith("_")})
            os.chmod(path, 0o600)
            return _result(path, load_config(path), True, "research_setup_prepared")
    if cfg.get("projects") or cfg.get("_projects"):
        fail("BINDING_MULTI_PROJECT", "Research onboarding requires a dedicated project connection")
    if cfg["project_id"] != project_id:
        fail("PROJECT_DENIED", "Connection selects another project identity")
    proposed = _binding(cfg, root, writable_roots, readonly_roots, recipes)
    admission = _admission(cfg, admit_tools)
    if cfg.get("research_project") == proposed and cfg.get("admitted_tools") == admission:
        if expected_config_revision and expected_config_revision != cfg["_config_revision"]:
            fail("CONFIG_CHANGED", "Connection differs from the expected configuration revision")
        return _result(path, cfg, False, "research_setup_unchanged")
    if not authorized:
        fail("AUTHORIZATION_REQUIRED", "Changing an existing connection requires --authorized")
    if expected_config_revision != cfg["_config_revision"]:
        fail("CONFIG_CHANGED", "Read the current config revision before changing research authorization")
    with locked(cfg, "routing"):
        with locked(cfg, "build"):
            current = load_config(path)
            if current["_config_revision"] != cfg["_config_revision"]:
                fail("CONFIG_CHANGED", "Connection changed while acquiring research configuration locks")
            _idle(current)
            candidate = {key: value for key, value in current.items() if not key.startswith("_")}
            candidate["research_project"] = proposed
            if admission is not None:
                candidate["admitted_tools"] = admission
            validate_config({**candidate, "_config_path": str(path)})
            from paper_studio.security.policy import resolve_projects
            resolve_projects(candidate)
            before = path.read_bytes()
            after = encoded(candidate)
            records = Path(current["state_root"]) / "research-operations"
            records.mkdir(parents=True, exist_ok=True, mode=0o700)
            operation_id = "research-" + uuid.uuid4().hex
            backup = records / (operation_id + ".before")
            receipt = records / (operation_id + ".json")
            dep._private_write(backup, before)
            record = {
                "schema": "paper-studio.research-authorization.v1",
                "project_id": project_id, "root": str(root), "config_path": str(path),
                "before_sha256": sha(before), "after_sha256": sha(after),
                "backup": str(backup), "status": "prepared",
            }
            dep._private_write(receipt, encoded(record))
            try:
                if path.read_bytes() != before:
                    fail("CONFIG_CHANGED", "Connection changed before research configuration write")
                dep._write(path, after, path.stat().st_mode & 0o777)
                verified = load_config(path)
                if verified["research_project"] != proposed:
                    fail("CONFIG_CHANGED", "Research authorization readback differs")
                record["status"] = "applied"
                dep._record(receipt, record)
            except Exception:
                if path.read_bytes() == after:
                    dep._write(path, before, path.stat().st_mode & 0o777)
                record["status"] = "failed"
                dep._record(receipt, record)
                raise
    result = _result(path, verified, False, "research_authorization_updated")
    result["record"] = str(receipt)
    return result
