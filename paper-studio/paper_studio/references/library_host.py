"""Route project literature operations to the host owning their persisted paths."""
from __future__ import annotations

import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys

from paper_studio.bootstrap.workspace import BootstrapError, _project_metadata, _read, relative
from paper_studio.references.corpus_runtime import windows_to_wsl

PROJECT_COMMANDS = {"bind", "sync", "status", "ask", "recall", "follow", "cache-drive", "drive-render", "drive-confirm"}
PATH_FLAGS = {"--project-root", "--paper-root", "--state-root", "--connection-config",
              "--fulltext-registry", "--additions", "--project-bibliography", "--drive-listing", "--receipt", "--pdf"}
WORKER = """import json,os,sys
from pathlib import Path
module_root = sys.argv[1]
arguments = json.loads(sys.argv[2])
sys.path.insert(0, module_root)
checkout_root = Path(module_root).parent
if (checkout_root / 'management' / '__init__.py').is_file():
    sys.path.insert(1, str(checkout_root))
os.environ['PAPER_LITERATURE_HOST_WORKER'] = '1'
try:
    import yaml
except ImportError:
    helper = Path.home() / '.local/bin/codex-toolchain'
    if helper.is_file() and os.environ.get('PAPER_LITERATURE_HOST_YAML_BRIDGE') != '1':
        import subprocess
        from paper_studio.references.library_host import WORKER
        env = os.environ.copy()
        env['PAPER_LITERATURE_HOST_YAML_BRIDGE'] = '1'
        command = [str(helper), 'run', 'python', '--host', 'wsl', '--',
                   '-I', '-X', 'utf8', '-B', '-c', WORKER, module_root, sys.argv[2]]
        raise SystemExit(subprocess.run(command, env=env, check=False).returncode)
    print('当前 WSL Python 缺少 PyYAML。请使用本机已配置的科研 Python 环境运行文献入口。', file=sys.stderr)
    raise SystemExit(1)
from paper_studio.references.corpus import main
raise SystemExit(main(arguments))
"""


def _windows_host():
    return os.name == "nt"


def _flag(arguments, flag):
    for index, value in enumerate(arguments):
        if value.startswith(flag + "="):
            return value[len(flag) + 1:]
        if value == flag and index + 1 < len(arguments):
            return arguments[index + 1]
    return None


def _distro(value):
    if not value:
        return None
    drive = PureWindowsPath(str(value)).drive
    match = re.fullmatch(r"\\\\(?:wsl\$|wsl[.]localhost)\\([^\\]+)", drive, flags=re.I)
    return match[1] if match else None


def _is_posix(value):
    return isinstance(value, str) and value.startswith("/") and not value.startswith("//")


def _metadata(path):
    try:
        value = json.loads(_read(Path(path), 1024 * 1024))
    except FileNotFoundError:
        return None
    if not isinstance(value, dict):
        raise ValueError("项目文献绑定需为 JSON 对象。")
    return value


def _find_pointer(start):
    root = Path(start)
    for directory in (root, *root.parents):
        pointer = directory / ".paper-literature.json"
        if pointer.exists():
            return directory, _metadata(pointer)
        for paper in (directory, directory / "PaperWriting", directory / "PaperWrite", directory / "paperwriting"):
            contract_path = paper / "PROJECT.yaml"
            if not contract_path.is_file():
                continue
            metadata = _project_metadata(contract_path)
            reviews = relative(metadata.get("logical_paths", {}).get("reviews", "reviews"))
            alternate = paper / reviews / ".paper-literature.json"
            if alternate.is_file():
                return directory, _metadata(alternate)
        if (directory / ".git").exists():
            break
    return root, None


def _distribution(candidates):
    values = {str(value) for value in candidates if value}
    if len({value.casefold() for value in values}) > 1:
        raise ValueError("工程路径指向不同 WSL 发行版，请使用同一工程所属的发行版。")
    if values:
        selected = next(iter(values))
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", selected):
            raise ValueError("文献库登记的 WSL 发行版名称无效。")
        return selected
    executable = shutil.which("wsl.exe")
    if not executable:
        raise ValueError("此文献库使用 WSL 路径，请在已有 WSL 宿主运行。")
    result = subprocess.run([executable, "--list", "--quiet"], capture_output=True, timeout=15, check=False)
    raw = result.stdout
    decoded = raw.decode("utf-16-le", errors="replace") if b"\0" in raw else raw.decode("utf-8", errors="replace")
    names = [line.strip().lstrip("\ufeff").strip() for line in decoded.splitlines() if line.strip()]
    if result.returncode or len(names) != 1:
        raise ValueError("请从该工程的 WSL 路径打开，或设置 PAPER_LITERATURE_WSL_DISTRIBUTION 指定实际发行版。")
    return _distribution(names)


def _native_path(value, distro):
    if _windows_host() and _is_posix(value):
        mounted = re.fullmatch(r"/mnt/([a-zA-Z])(?:/(.*))?", value)
        if mounted:
            return mounted[1].upper() + ":\\" + (mounted[2] or "").replace("/", "\\")
        return "\\\\wsl.localhost\\" + distro + value.replace("/", "\\")
    return value


def _context(arguments, cwd):
    explicit = _flag(arguments, "--project-root")
    start = explicit or cwd
    candidates = [_distro(start), _distro(cwd), _distro(Path(__file__).absolute()),
                  os.environ.get("PAPER_LITERATURE_WSL_DISTRIBUTION")]
    if _windows_host() and _is_posix(start):
        distro = _distribution(candidates)
        candidates.append(distro)
        start = _native_path(start, distro)
    elif _windows_host() and _distro(start):
        start = _native_path(windows_to_wsl(start, _distro(start)), _distro(start))
    if not Path(start).is_absolute():
        start = Path(cwd) / start
    directory, pointer = _find_pointer(start)
    owner = pointer.get("owner_host") if pointer else None
    if owner is not None and owner not in {"windows", "posix"}:
        raise ValueError("文献库的 owner_host 登记无效。")
    if pointer:
        candidates.append(pointer.get("wsl_distribution"))
        state = pointer.get("state_root")
        candidates.append(_distro(state))
        if owner is None:
            owner = "posix" if _is_posix(state) else "windows" if PureWindowsPath(str(state)).is_absolute() else None
        if state:
            distro = _distribution(candidates) if _windows_host() and _is_posix(state) else None
            binding = _metadata(Path(_native_path(state, distro)) / "binding.json")
            if binding:
                project = binding.get("project_root")
                candidates.append(_distro(project))
                inferred = "posix" if _is_posix(project) else "windows" if PureWindowsPath(str(project)).is_absolute() else None
                if owner and inferred and owner != inferred:
                    raise ValueError("文献库登记宿主与工程路径不一致，请核对原绑定。")
                owner = owner or inferred
    config = _flag(arguments, "--connection-config")
    if arguments[0] == "bind" and config:
        candidates.append(_distro(config))
        if _is_posix(config):
            owner = "posix"
        elif _windows_host() or not PureWindowsPath(config).is_absolute():
            location = Path(config) if Path(config).is_absolute() else Path(cwd) / config
            metadata = _metadata(location)
            if metadata:
                project = metadata.get("project_root")
                if _is_posix(project):
                    owner = "posix"
                elif PureWindowsPath(str(project)).is_absolute():
                    owner = "windows"
                candidates.append(_distro(project))
    if owner is None and any(candidates):
        owner = "posix"
    return {"owner": owner, "directory": str(directory), "pointer": pointer, "distributions": candidates}


def _translate(arguments, cwd, distro):
    def convert(value):
        if _is_posix(value):
            return windows_to_wsl(value, distro)
        path = PureWindowsPath(value)
        if not path.is_absolute():
            path = PureWindowsPath(ntpath.normpath(str(PureWindowsPath(cwd) / path)))
        return windows_to_wsl(str(path), distro)
    result = []
    position = 0
    while position < len(arguments):
        value = arguments[position]
        flag, separator, embedded = value.partition("=")
        if flag in PATH_FLAGS:
            if separator:
                result.append(flag + "=" + convert(embedded))
            elif position + 1 < len(arguments):
                result.extend([flag, convert(arguments[position + 1])])
                position += 1
            else:
                result.append(value)
        else:
            result.append(value)
        position += 1
    return result


def dispatch(arguments):
    """Return the owning host's exit code, or None for the current host."""
    if (not arguments or arguments[0] not in PROJECT_COMMANDS
            or os.environ.get("PAPER_LITERATURE_HOST_WORKER") == "1"):
        return None
    try:
        cwd = str(Path.cwd())
        context = _context(arguments, cwd)
        owner = context["owner"]
        if _windows_host() and owner == "posix":
            distro = _distribution(context["distributions"])
            executable = shutil.which("wsl.exe")
            if not executable:
                raise ValueError("请在该文献库所属的 WSL 工程目录运行当前命令。")
            module_root = windows_to_wsl(Path(__file__).absolute().parents[2], distro)
            command = [executable, "--distribution", distro, "--cd", windows_to_wsl(cwd, distro),
                       "--exec", "python3", "-I", "-X", "utf8", "-B", "-c", WORKER, module_root,
                       json.dumps(_translate(arguments, cwd, distro), ensure_ascii=False)]
            return subprocess.run(command, check=False).returncode
        if not _windows_host() and owner == "windows":
            print("此文献库由 Windows 宿主管理，请在 Windows Codex 中打开同一工程并运行当前命令。"
                  "工程入口 " + context["directory"], file=sys.stderr)
            return 1
    except KeyboardInterrupt:
        return 130
    except (BootstrapError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print("文献库宿主接入未完成。" + str(error), file=sys.stderr)
        return 1
    return None
