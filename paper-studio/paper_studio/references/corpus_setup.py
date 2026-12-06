"""Explicit installation of the locked, offline-retrieval PaperQA environment."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler

from paper_studio.bootstrap.workspace import _atomic, _lock, _read, digest, encoded, no_links
from paper_studio.references import corpus_runtime as runtime

OWNER_SCHEMA = "paper-studio.paperqa-environment.v1"
DEFAULT_CONFIG = Path.home() / ".config/webPaperWriting/paperqa-runtime.json"


class SetupError(runtime.EngineError):
    pass


def _error(code, message, action):
    return SetupError(code, message, action)


def installation_spec(engine_scripts=None):
    from paper_studio.references.engines import paperqa_native as bundled
    scripts = runtime.discover_scripts(engine_scripts)
    version, _ = runtime._pinned(scripts)
    lock = Path(bundled.__file__).parent / ("requirements-paperqa-" + version + "-linux-py312.txt")
    if version != bundled.PINNED_VERSION or not lock.is_file():
        raise _error("LOCK_UNAVAILABLE", "当前软件没有与此适配器匹配的安装锁。",
                     "使用同一发行版的内置适配器，或通过 --engine-scripts 选择它。")
    raw = _read(lock, 1024 * 1024)
    lines = raw.decode("utf-8").splitlines()
    if not lines or any(not re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+!-]+", line) for line in lines):
        raise _error("LOCK_INVALID", "安装锁中存在未固定的依赖。", "重新取得同一发行版的完整安装锁。")
    return {"version": version, "scripts": scripts, "lock": lock, "lock_sha256": digest(raw),
            "tokenizer_name": bundled.TOKENIZER_NAME, "tokenizer_sha256": bundled.TOKENIZER_SHA256,
            "tokenizer_url": bundled.TOKENIZER_URL, "tokenizer_dir": bundled.DEFAULT_TOKENIZER_DIR}


def _process(command, log, *, timeout=1800):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    try:
        result = subprocess.run(command, cwd=str(Path.home()), env=env, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _error("INSTALL_PROCESS_FAILED", "独立环境安装过程未完成。",
                     "保留现有专用目录，核对本机 Python、网络或离线包后重跑 engine-setup。") from error
    _atomic(log, (result.stdout + "\n" + result.stderr).encode("utf-8"), exclusive=True)
    if result.returncode:
        raise _error("INSTALL_PROCESS_FAILED", "独立环境安装过程返回失败。",
                     "检查专用环境中的本次安装日志，准备完整依赖或离线 wheel 后重跑 engine-setup。")
    return result.stdout


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise _error("TOKENIZER_DOWNLOAD_FAILED", "分词器下载地址发生跳转。", "核对当前发行版中的官方资源地址。")


def _tokenizer(spec, directory, offline):
    directory = no_links(Path(directory))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / spec["tokenizer_name"]
    if path.is_file() and digest(_read(path, 8 * 1024 * 1024)) == spec["tokenizer_sha256"]:
        return {"reused": True, "sha256": spec["tokenizer_sha256"]}
    if path.exists():
        raise _error("TOKENIZER_INTEGRITY_MISMATCH", "已有分词资源与发行版校验值不符。",
                     "保留该文件供检查，使用 --tokenizer-dir 指定新的专用目录后重跑。")
    if offline:
        raise _error("TOKENIZER_UNAVAILABLE", "离线安装尚缺已核验的分词资源。",
                     "先将发行版指定的官方分词文件放到 --tokenizer-dir，再重跑 --offline。")
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(Request(spec["tokenizer_url"]), timeout=60) as response:
            if response.geturl() != spec["tokenizer_url"]:
                raise ValueError("Unexpected tokenizer origin")
            raw = response.read(8 * 1024 * 1024 + 1)
    except Exception as error:
        if isinstance(error, SetupError):
            raise
        raise _error("TOKENIZER_DOWNLOAD_FAILED", "官方离线分词资源下载未完成。",
                     "检查网络后重跑，或准备发行版要求的离线分词文件。") from error
    if len(raw) > 8 * 1024 * 1024 or digest(raw) != spec["tokenizer_sha256"]:
        raise _error("TOKENIZER_INTEGRITY_MISMATCH", "下载的分词资源校验未通过。",
                     "保留本次安装回执，核对官方资源与当前发行版要求。")
    _atomic(path, raw, exclusive=True)
    return {"reused": False, "sha256": spec["tokenizer_sha256"]}


def _environment(path, version):
    path = no_links(Path(path))
    if str(path).startswith("/mnt/"):
        raise _error("ENVIRONMENT_HOST_MISMATCH", "WSL 的独立 Python 环境需要位于 Linux 原生目录。",
                     "使用默认专用环境，或给 --environment 提供 Linux 用户目录下的新路径。")
    marker = path / "paperqa-environment.json"
    owner = {"schema": OWNER_SCHEMA, "version": version, "environment": str(path)}
    if path.exists():
        if not path.is_dir() or not marker.is_file() or json.loads(_read(marker, 4096)) != owner:
            raise _error("ENVIRONMENT_EXISTS", "选定目录已有其他内容。",
                         "使用 --environment 指定一个新的专用目录，或复用已通过 engine-status 的环境。")
    else:
        path.mkdir(parents=True)
        _atomic(marker, encoded(owner), exclusive=True)
    return path


def _bind(config, value):
    config = no_links(Path(config))
    config.parent.mkdir(parents=True, exist_ok=True)
    with _lock(config.with_name(config.name + ".lock")):
        _write_binding(config, value)


def _write_binding(config, value):
    if config.exists():
        existing = json.loads(_read(config, 64 * 1024))
        if existing == value:
            return
        if existing.get("schema") != runtime.CONFIG_SCHEMA:
            raise _error("RUNTIME_CONFIG_EXISTS", "运行配置位置已有其他内容。",
                         "用 --runtime-config 指定新的配置文件。")
        backup = config.with_name(config.name + "." + digest(encoded(existing))[:16] + ".previous")
        if not backup.exists():
            _atomic(backup, _read(config, 64 * 1024), exclusive=True)
        _atomic(config, encoded(value))
    else:
        _atomic(config, encoded(value), exclusive=True)


def setup(*, environment=None, base_python=None, tokenizer_dir=None, wheelhouse=None, offline=False,
          runtime_config=None, engine_scripts=None):
    """Install only through this explicit entry and finish with a true offline probe."""
    if os.name == "nt":
        return _windows_setup(environment=environment, base_python=base_python, tokenizer_dir=tokenizer_dir,
                              wheelhouse=wheelhouse, offline=offline, runtime_config=runtime_config,
                              engine_scripts=engine_scripts)
    if environment is None and base_python is None and tokenizer_dir is None and runtime_config is None:
        try:
            return {"status": "already_ready", **runtime.status(engine_scripts=engine_scripts)}
        except runtime.EngineError:
            pass
    spec = installation_spec(engine_scripts)
    environment = Path(environment) if environment else Path.home() / ".local/share/venvs" / (
        "webpaperwriting-paperqa-" + spec["version"])
    python = environment / "bin/python"
    tokenizer_dir = no_links(Path(tokenizer_dir) if tokenizer_dir else spec["tokenizer_dir"])
    config = no_links(Path(runtime_config) if runtime_config else DEFAULT_CONFIG)
    if python.is_file():
        ready = None
        try:
            ready = runtime._local_status({"engine_scripts": str(spec["scripts"]), "python": str(python),
                                           "tokenizer_dir": str(tokenizer_dir)})
        except runtime.EngineError:
            pass
        if ready:
            _bind(config, {"schema": runtime.CONFIG_SCHEMA, "python": str(python),
                           "engine_scripts": str(spec["scripts"]), "tokenizer_dir": str(tokenizer_dir)})
            return {"status": "already_ready", **ready, "runtime_config": str(config)}
    if sys.platform != "linux":
        raise _error("INSTALL_PLATFORM_UNVERIFIED", "当前发行版的完整安装锁针对 Linux/WSL Python 3.12。",
                     "在选定的 Linux/WSL 宿主运行 engine-setup。")
    base_python = str(base_python or sys.executable)
    code, version = runtime._run([base_python, "-I", "-B", "-c",
                                 "import json,sys; print(json.dumps({'version':list(sys.version_info[:2])}))"])
    if code or version.get("version") != [3, 12]:
        raise _error("PYTHON_VERSION_UNAVAILABLE", "完整依赖锁需要 Python 3.12。",
                     "安装 Python 3.12 的 venv 支持，并用 --base-python 指定该解释器。")
    if offline and not wheelhouse:
        raise _error("WHEELHOUSE_REQUIRED", "离线安装需要明确的依赖包目录。",
                     "提供包含锁定依赖的 --wheelhouse，或运行允许公开包下载的 engine-setup。")
    if wheelhouse is not None:
        wheelhouse = no_links(Path(wheelhouse))
        if not wheelhouse.is_dir():
            raise _error("WHEELHOUSE_UNAVAILABLE", "选定的依赖包目录不存在。", "核对 --wheelhouse 的绝对路径。")
    environment = _environment(environment, spec["version"])
    lock = environment / ".paperqa-setup.lock"
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise _error("INSTALL_BUSY", "同一专用环境有安装尚未结束。", "等该次安装完成；中断后先核实原进程和回执。") from error
    os.close(fd)
    run_id = str(time.time_ns())
    report = {"schema": "paper-studio.paperqa-setup.v1", "version": spec["version"],
              "lock_sha256": spec["lock_sha256"], "offline": offline, "status": "started"}
    try:
        _process([base_python, "-m", "venv", str(environment)], environment / (run_id + "-venv.log"), timeout=120)
        command = [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                   "install", "--no-input", "--no-deps", "-r", str(spec["lock"])]
        if offline:
            command.extend(["--no-index", "--find-links", str(wheelhouse)])
        else:
            command.extend(["--index-url", "https://pypi.org/simple"])
            if wheelhouse:
                command.extend(["--find-links", str(wheelhouse)])
        _process(command, environment / (run_id + "-pip.log"))
        _process([str(python), "-I", "-m", "pip", "check"], environment / (run_id + "-check.log"), timeout=120)
        report["tokenizer"] = _tokenizer(spec, tokenizer_dir, offline)
        ready = runtime._local_status({"engine_scripts": str(spec["scripts"]), "python": str(python),
                                       "tokenizer_dir": str(tokenizer_dir)})
        _bind(config, {"schema": runtime.CONFIG_SCHEMA, "python": str(python),
                       "engine_scripts": str(spec["scripts"]), "tokenizer_dir": str(tokenizer_dir)})
        report.update(status="ready", runtime=ready, runtime_config=str(config))
    except Exception as error:
        report.update(status="failed", error=error.as_dict() if isinstance(error, runtime.EngineError)
                      else {"code": "INSTALL_FAILED", "message": "检查专用环境的安装日志后重跑。"})
        raise
    finally:
        _atomic(environment / (run_id + "-setup.json"), encoded(report), exclusive=True)
        lock.unlink()
    return report


def _windows_setup(**kwargs):
    config = kwargs.get("runtime_config")
    selected = runtime._settings(kwargs.get("engine_scripts"), config=config if config and Path(config).is_file() else None)
    prefix, distribution = runtime._wsl_prefix(selected)
    root = runtime.windows_to_wsl(Path(__file__).absolute().parents[2], distribution)
    flags = {"environment": "--environment", "base_python": "--base-python", "tokenizer_dir": "--tokenizer-dir",
             "wheelhouse": "--wheelhouse", "runtime_config": "--runtime-config", "engine_scripts": "--engine-scripts"}
    args = ["--worker-setup"]
    for field, flag in flags.items():
        if kwargs.get(field):
            args.extend([flag, runtime.windows_to_wsl(kwargs[field], distribution)])
    if kwargs.get("offline"):
        args.append("--offline")
    worker = "import sys; sys.path.insert(0,sys.argv.pop(1)); from paper_studio.references.corpus_setup import main; raise SystemExit(main())"
    code, result = runtime._run([*prefix, "python3", "-I", "-X", "utf8", "-B", "-c", worker, root, *args],
                                timeout=2400)
    if code:
        error = result.get("error", {})
        raise _error(error.get("code", "INSTALL_FAILED"), error.get("message", "WSL 安装未完成。"),
                     error.get("next_action", "检查选定 WSL 的 Python 和安装日志。"))
    return {**result, "host": "wsl"}


def add_setup_command(commands):
    parser = commands.add_parser("engine-setup", help="准备独立 PaperQA2 环境及已校验的离线资源")
    add_args(parser)
    parser.set_defaults(action_handler=run_cli)


def add_args(parser):
    for field in ("environment", "base-python", "tokenizer-dir", "wheelhouse", "runtime-config", "engine-scripts"):
        parser.add_argument("--" + field)
    parser.add_argument("--offline", action="store_true")


def run_cli(args):
    try:
        result = setup(environment=args.environment, base_python=args.base_python, tokenizer_dir=args.tokenizer_dir,
                       wheelhouse=args.wheelhouse, offline=args.offline, runtime_config=args.runtime_config,
                       engine_scripts=args.engine_scripts)
    except Exception as error:
        details = error.as_dict() if isinstance(error, runtime.EngineError) else {
            "code": "INSTALL_FAILED", "message": "独立环境安装未完成。",
            "next_action": "核对选定的环境路径、Python 与专用安装日志后重跑 engine-setup。"}
        print(json.dumps({"ok": False, "error": details}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker-setup", action="store_true")
    add_args(parser)
    return run_cli(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
