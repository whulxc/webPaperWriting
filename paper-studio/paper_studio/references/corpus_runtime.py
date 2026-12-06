"""Discover an installed offline PaperQA runtime and invoke it across hosts."""
from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import subprocess
import sys

from paper_studio.bootstrap.workspace import _read, digest, no_links

CONFIG_SCHEMA = "paper-studio.paperqa-runtime.v1"
STATUS_SCHEMA = "paper-studio.paperqa-runtime-status.v1"
ENV_FIELDS = {"engine_scripts": "PAPERQA_ENGINE_SCRIPTS", "python": "PAPERQA_ENGINE_PYTHON",
              "tokenizer_dir": "TIKTOKEN_CACHE_DIR", "wsl_distribution": "PAPERQA_WSL_DISTRIBUTION"}
PROBE = """
import importlib.util, json, sys
name = '_paper_studio_verified_runtime_probe'
try:
    spec = importlib.util.spec_from_file_location(name, sys.argv[1] + '/paperqa_native.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    with module.no_network() as network:
        module.native(sys.argv[2] or None)
    if network['attempts']:
        raise ValueError('NETWORK_ATTEMPTED')
    print(json.dumps({'ready':True, 'version':module.PINNED_VERSION, 'network_requests':0}))
except Exception as error:
    known = {'PAPERQA_VERSION_MISMATCH','HASH_VERIFIED_CACHED_TOKENIZER_REQUIRED','NETWORK_ATTEMPTED'}
    code = str(error) if type(error) is ValueError and str(error) in known else (
        'DEPENDENCY_UNAVAILABLE' if isinstance(error, ImportError) else 'ENGINE_PROBE_FAILED')
    print(json.dumps({'ready':False,'code':code}))
    sys.exit(1)
"""
WORKER = """
import sys
sys.path.insert(0, sys.argv.pop(1))
from paper_studio.references.corpus_runtime import main
raise SystemExit(main())
"""


class EngineError(ValueError):
    def __init__(self, code, message, next_action):
        self.code, self.next_action = code, next_action
        super().__init__(message)

    def as_dict(self):
        return {"code": self.code, "message": str(self), "next_action": self.next_action}


def _failure(code):
    messages = {
        "ENGINE_NOT_CONFIGURED": ("未找到本机文献检索适配器。", "安装本机 literature-research，或设置 PAPERQA_ENGINE_SCRIPTS 为已核适配器的 scripts 目录。"),
        "ENGINE_PYTHON_UNAVAILABLE": ("未找到与适配器匹配的 PaperQA Python 环境。", "将 PAPERQA_ENGINE_PYTHON 指向已安装 PaperQA 的独立 Python，运行 paper-literature engine-status 核对。"),
        "DEPENDENCY_UNAVAILABLE": ("选定 Python 缺少 PaperQA 或 PDF 读取依赖。", "选择已安装匹配版本 paper-qa、paper-qa-pypdf 和 pypdf 的独立环境。"),
        "PAPERQA_VERSION_MISMATCH": ("PaperQA 的实际版本与文献适配器不一致。", "选择适配器要求的独立环境，保留原项目材料和缓存。"),
        "HASH_VERIFIED_CACHED_TOKENIZER_REQUIRED": ("缺少通过校验的离线分词资源。", "按文献检索适配器的安装记录准备其离线分词资源，或设置 TIKTOKEN_CACHE_DIR。"),
        "WSL_UNAVAILABLE": ("此 Windows 宿主未找到可调用的 WSL。", "指定原生 PaperQA 独立环境，或在现有 WSL 安装同一工作流并重试。"),
        "PATH_HOST_MISMATCH": ("文献路径与选定的运行宿主不一致。", "使用选定 WSL 能读取的绝对路径，跨宿主文件可使用 Windows 盘符或该 WSL 的 UNC 路径。"),
        "RUNTIME_CONFIG_INVALID": ("PaperQA 运行配置格式或路径无效。", "核对显式运行配置的 schema、绝对 Python 路径和已安装适配器目录。"),
    }
    message, action = messages.get(code, ("PaperQA 本机入口检查未通过。", "运行 paper-literature engine-status 检查本机环境、适配器和离线资源。"))
    return EngineError(code, message, action)


def _settings(engine_scripts=None, engine_python=None, config=None):
    selected = {}
    config = config or os.environ.get("PAPERQA_RUNTIME_CONFIG")
    default = Path.home() / ".config/webPaperWriting/paperqa-runtime.json"
    if not config and default.is_file():
        config = default
    if config:
        value = json.loads(_read(no_links(Path(config)), 64 * 1024))
        fields = {"schema", "engine_scripts", "python", "tokenizer_dir", "wsl_distribution"}
        if not isinstance(value, dict) or value.get("schema") != CONFIG_SCHEMA or set(value) - fields:
            raise _failure("RUNTIME_CONFIG_INVALID")
        selected.update({k: v for k, v in value.items() if k != "schema"})
    for field, variable in ENV_FIELDS.items():
        if os.environ.get(variable):
            selected[field] = os.environ[variable]
    if engine_scripts is not None:
        selected["engine_scripts"] = str(engine_scripts)
    if engine_python is not None:
        selected["python"] = str(engine_python)
    if any(not isinstance(value, str) or not value or "\0" in value for value in selected.values()):
        raise _failure("RUNTIME_CONFIG_INVALID")
    return selected


def _pinned(scripts):
    raw = _read(no_links(Path(scripts)) / "paperqa_native.py", 2 * 1024 * 1024)
    tree = ast.parse(raw)
    for statement in tree.body:
        if (isinstance(statement, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PINNED_VERSION"
                                                    for t in statement.targets)
                and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)):
            version = statement.value.value
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
                return version, digest(raw)
    raise _failure("RUNTIME_CONFIG_INVALID")


def _scripts(selected):
    if selected.get("engine_scripts"):
        path = no_links(Path(selected["engine_scripts"]))
        if not (path / "paperqa_native.py").is_file():
            raise _failure("ENGINE_NOT_CONFIGURED")
        return path
    candidates = [Path.home() / ".agents/skills/literature-research/scripts",
                  Path.home() / ".codex/skills/literature-research/scripts"]
    if os.environ.get("CODEX_HOME"):
        candidates.append(Path(os.environ["CODEX_HOME"]) / "skills/literature-research/scripts")
    candidates.append(Path(__file__).absolute().parent / "engines")
    for candidate in candidates:
        if (candidate / "paperqa_native.py").is_file():
            return no_links(candidate.resolve())
    raise _failure("ENGINE_NOT_CONFIGURED")


def _run(command, *, timeout=60, env=None):
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                                timeout=timeout, env=env, cwd=str(Path.home()), check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _failure("ENGINE_PYTHON_UNAVAILABLE") from error
    try:
        value = json.loads(result.stdout)
    except (ValueError, UnicodeError) as error:
        raise _failure("ENGINE_PROBE_FAILED") from error
    return result.returncode, value


def _local_status(selected):
    scripts = _scripts(selected)
    version, sha = _pinned(scripts)
    python = selected.get("python")
    if python:
        candidates = [Path(python)]
    else:
        name = "python.exe" if os.name == "nt" else "python"
        folder = "Scripts" if os.name == "nt" else "bin"
        candidates = [Path(sys.executable), Path.home() / ".local/share/venvs" /
                      ("literature-research-paperqa-" + version) / folder / name]
    last = None
    for candidate in dict.fromkeys(candidates):
        if not candidate.is_absolute() or not candidate.is_file():
            continue
        code, probe = _run([str(candidate), "-I", "-X", "utf8", "-B", "-c", PROBE, str(scripts),
                            selected.get("tokenizer_dir", "")])
        if code == 0 and probe.get("ready") is True and probe.get("version") == version:
            return {"schema": STATUS_SCHEMA, "ready": True, "host": "windows" if os.name == "nt" else "posix",
                    "python": str(candidate), "engine_scripts": str(scripts), "version": version,
                    "engine_sha256": sha, "tokenizer_dir": selected.get("tokenizer_dir"),
                    "wsl_distribution": os.environ.get("WSL_DISTRO_NAME"),
                    "network_requests": 0, "answer_model_requests": 0}
        last = probe.get("code")
    raise _failure(last or "ENGINE_PYTHON_UNAVAILABLE")


def windows_to_wsl(value, distribution=None):
    value = str(value)
    if value.startswith("/"):
        if ".." in PurePosixPath(value).parts:
            raise _failure("PATH_HOST_MISMATCH")
        return value
    path = PureWindowsPath(value)
    if not path.is_absolute() or ".." in path.parts:
        raise _failure("PATH_HOST_MISMATCH")
    if path.drive.startswith("\\\\"):
        match = re.fullmatch(r"\\\\(?:wsl\$|wsl\.localhost)\\([^\\]+)", path.drive, flags=re.I)
        if not match or distribution and match[1].casefold() != distribution.casefold():
            raise _failure("PATH_HOST_MISMATCH")
        return "/" + "/".join(path.parts[1:])
    if re.fullmatch(r"[A-Za-z]:", path.drive):
        return "/mnt/" + path.drive[0].lower() + "/" + "/".join(path.parts[1:])
    raise _failure("PATH_HOST_MISMATCH")


def _distribution(selected):
    explicit = selected.get("wsl_distribution")
    if explicit:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", explicit):
            raise _failure("RUNTIME_CONFIG_INVALID")
        return explicit
    for value in (str(Path(__file__).absolute()), selected.get("engine_scripts", "")):
        path = PureWindowsPath(value)
        match = re.fullmatch(r"\\\\(?:wsl\$|wsl\.localhost)\\([^\\]+)", path.drive, flags=re.I)
        if match:
            return match[1]
    return None


def _wsl_prefix(selected):
    executable = shutil.which("wsl.exe")
    if not executable:
        raise _failure("WSL_UNAVAILABLE")
    distribution = _distribution(selected)
    return [executable, *(["--distribution", distribution] if distribution else []), "--exec"], distribution


def _wsl_status(selected):
    prefix, distribution = _wsl_prefix(selected)
    root = windows_to_wsl(Path(__file__).absolute().parents[2], distribution)
    args = ["--worker-status"]
    for field, flag in (("engine_scripts", "--engine-scripts"), ("python", "--engine-python"),
                        ("tokenizer_dir", "--tokenizer-dir")):
        if selected.get(field):
            args.extend([flag, windows_to_wsl(selected[field], distribution)])
    code, value = _run([*prefix, "python3", "-I", "-X", "utf8", "-B", "-c", WORKER, root, *args])
    if code != 0 or value.get("ready") is not True:
        raise _failure(value.get("error", {}).get("code", "ENGINE_PROBE_FAILED"))
    distribution = value.get("wsl_distribution") or distribution
    if distribution:
        prefix = [prefix[0], "--distribution", distribution, "--exec"]
    return {**value, "host": "wsl", "wsl_distribution": distribution, "_prefix": prefix, "_module_root": root}


def resolve_runtime(*, engine_scripts=None, engine_python=None, config=None):
    selected = _settings(engine_scripts, engine_python, config)
    if os.name == "nt":
        native = selected.get("python")
        if native and PureWindowsPath(native).is_absolute():
            return _local_status(selected)
        return _wsl_status(selected)
    return _local_status(selected)


def discover_scripts(engine_scripts=None):
    """Find installed reader scripts without requiring the PaperQA environment."""
    selected = _settings(engine_scripts)
    explicit_posix = os.name == "nt" and selected.get("engine_scripts", "").startswith("/")
    if not explicit_posix:
        try:
            return _scripts(selected)
        except EngineError:
            if os.name != "nt" or selected.get("engine_scripts"):
                raise
    prefix, distribution = _wsl_prefix(selected)
    root = windows_to_wsl(Path(__file__).absolute().parents[2], distribution)
    args = ["--worker-script-location"]
    if selected.get("engine_scripts"):
        args.extend(["--engine-scripts", windows_to_wsl(selected["engine_scripts"], distribution)])
    code, value = _run([*prefix, "python3", "-I", "-X", "utf8", "-B", "-c", WORKER, root, *args])
    distribution = value.get("wsl_distribution") or distribution
    if code or not value.get("ready") or not distribution:
        raise _failure(value.get("error", {}).get("code", "ENGINE_NOT_CONFIGURED"))
    target = Path("\\\\wsl.localhost\\" + distribution + value["engine_scripts"].replace("/", "\\"))
    return no_links(target)


def status(*, engine_scripts=None, engine_python=None, config=None):
    result = resolve_runtime(engine_scripts=engine_scripts, engine_python=engine_python, config=config)
    return {key: value for key, value in result.items() if not key.startswith("_")}


def query(bundle, question, *, cache_dir, output, engine_scripts=None, engine_python=None,
          runtime_config=None, evidence_k=4):
    """Use the actual installed environment while retaining one immutable receipt."""
    from paper_studio.references import corpus_retrieve
    bundle_path = no_links(Path(bundle))
    _, _, rows = corpus_retrieve.load_inputs(bundle_path)
    if not rows:
        return corpus_retrieve.query(bundle, question, engine_scripts=engine_scripts, cache_dir=cache_dir,
                                     output=output, evidence_k=evidence_k)
    selected = resolve_runtime(engine_scripts=engine_scripts, engine_python=engine_python, config=runtime_config)
    prefix = selected.get("_prefix", [])
    distribution = selected.get("wsl_distribution")
    convert = (lambda path: windows_to_wsl(path, distribution)) if prefix else str
    root = selected.get("_module_root") or str(Path(__file__).absolute().parents[2])
    args = ["--worker-query", "--bundle", convert(bundle), "--question", question,
            "--cache", convert(cache_dir), "--output", convert(output),
            "--engine-scripts", selected["engine_scripts"], "--evidence-k", str(evidence_k)]
    if prefix:
        args.append("--windows-source-paths")
        if distribution:
            args.extend(["--source-distribution", distribution])
    if selected.get("tokenizer_dir"):
        args.extend(["--tokenizer-dir", selected["tokenizer_dir"]])
    command = [*prefix, selected["python"], "-I", "-X", "utf8", "-B", "-c", WORKER, root, *args]
    code, value = _run(command, timeout=300)
    if code:
        details = value.get("error", {})
        raise EngineError(details.get("code", "RETRIEVAL_FAILED"),
                          details.get("message", "PaperQA 本机检索未完成。"),
                          details.get("next_action", "核对本轮文献包和独立环境。"))
    if value.get("ok") is not True:
        raise _failure("ENGINE_PROBE_FAILED")
    # On Windows the original output path is directly readable. WSL absolute
    # input is also accepted when the caller provided a WSL path intentionally.
    path = Path(output)
    if os.name == "nt" and str(output).startswith("/"):
        distro = selected.get("wsl_distribution")
        if not distro:
            raise _failure("PATH_HOST_MISMATCH")
        path = Path("\\\\wsl.localhost\\" + distro + str(output).replace("/", "\\"))
    result = json.loads(_read(no_links(path), 4 * 1024 * 1024))
    if (result.get("schema") != corpus_retrieve.SCHEMA or result.get("question") != question
            or result.get("network_requests") != 0 or result.get("answer_model_requests") != 0):
        raise _failure("ENGINE_PROBE_FAILED")
    return result


def add_runtime_commands(commands):
    from paper_studio.references.corpus_setup import add_setup_command
    add_setup_command(commands)
    parser = commands.add_parser("engine-status", help="检查可实际运行的本机 PaperQA2 环境")
    parser.add_argument("--engine-scripts")
    parser.add_argument("--engine-python")
    parser.add_argument("--runtime-config", type=Path)
    parser.set_defaults(action_handler=run_status)


def run_status(args):
    try:
        result = status(engine_scripts=args.engine_scripts, engine_python=args.engine_python,
                        config=args.runtime_config)
    except Exception as error:
        details = error.as_dict() if isinstance(error, EngineError) else _failure("RUNTIME_CONFIG_INVALID").as_dict()
        print(json.dumps({"ready": False, "error": details}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    """Internal child entry, launched through argv without shell interpolation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker-status", action="store_true")
    parser.add_argument("--worker-script-location", action="store_true")
    parser.add_argument("--worker-query", action="store_true")
    parser.add_argument("--engine-scripts", type=Path)
    parser.add_argument("--engine-python", type=Path)
    parser.add_argument("--runtime-config", type=Path)
    parser.add_argument("--tokenizer-dir", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--question")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--evidence-k", type=int, default=4)
    parser.add_argument("--windows-source-paths", action="store_true")
    parser.add_argument("--source-distribution")
    args = parser.parse_args(argv)
    if args.tokenizer_dir:
        os.environ["TIKTOKEN_CACHE_DIR"] = str(args.tokenizer_dir)
    if args.worker_script_location:
        try:
            result = {"ready": True, "engine_scripts": str(_scripts(_settings(args.engine_scripts))),
                      "wsl_distribution": os.environ.get("WSL_DISTRO_NAME")}
        except Exception as error:
            details = error.as_dict() if isinstance(error, EngineError) else _failure("ENGINE_NOT_CONFIGURED").as_dict()
            print(json.dumps({"ready": False, "error": details}, ensure_ascii=False))
            return 1
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.worker_status:
        return run_status(args)
    if not args.worker_query or not all((args.bundle, args.question, args.cache, args.output, args.engine_scripts)):
        parser.error("Internal worker needs one complete query")
    from paper_studio.references import corpus_retrieve
    try:
        result = corpus_retrieve.query(
            args.bundle, args.question, engine_scripts=args.engine_scripts, cache_dir=args.cache,
            output=args.output, evidence_k=args.evidence_k,
            path_mapper=(lambda value: windows_to_wsl(value, args.source_distribution))
            if args.windows_source_paths else None)
    except Exception as error:
        print(json.dumps({"ok": False, "error": corpus_retrieve.error_details(error)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "status": result["status"], "project_id": result["project_id"],
                      "evidence_count": len(result["evidence"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
