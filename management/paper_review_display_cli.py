"""Dispatch the review CLI to its registered POSIX host from Windows."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

from management import paper_project
from management.paper_review_display import main as review_main


def _configuration(path, project_id):
    source = Path(path)
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 1024 * 1024:
        raise ValueError("Select the existing private POSIX connection configuration")
    value = json.loads(source.read_bytes())
    if not isinstance(value, dict):
        raise ValueError("The connection configuration must be an object")
    projects = value.get("projects", [])
    if not isinstance(projects, list):
        raise ValueError("The connection project registration must be a list")
    rows = [value, *projects]
    selected = [row for row in rows if isinstance(row, dict) and row.get("project_id") == project_id]
    if len(selected) != 1:
        raise ValueError("Select a project registered in this connection configuration")
    root = selected[0].get("project_root")
    if (not isinstance(root, str) or not root.startswith("/") or root == "/" or root.startswith("//")
            or str(PurePosixPath(root)) != root or ".." in PurePosixPath(root).parts):
        raise ValueError("This configuration contains Windows material metadata. Use the project's existing POSIX connection configuration.")
    return source


def _unc_configuration(value):
    match = re.match(r"^\\\\(?:wsl[.]localhost|wsl\$)\\([^\\]+)\\(.+)$", str(value), re.IGNORECASE)
    if match is None:
        return None
    parts = match.group(2).split(chr(92))
    if any(part in ("", ".", "..") or "/" in part or any(ord(char) < 32 for char in part) for part in parts):
        raise ValueError("Select the original WSL configuration without path traversal")
    return "/" + "/".join(parts)


def _distribution(config_path, requested, names):
    match = re.match(r"^\\\\(?:wsl[.]localhost|wsl\$)\\([^\\]+)\\", str(config_path), re.IGNORECASE)
    owner = match.group(1) if match else None
    if owner and requested and owner.casefold() != requested.casefold():
        raise ValueError("The selected WSL distribution differs from the configuration's owner")
    selected = owner or requested or (names[0] if len(names) == 1 else None)
    if selected is None:
        raise ValueError("Select the registered WSL host using --gateway-distribution")
    matches = [name for name in names if name.casefold() == selected.casefold()]
    if len(matches) != 1:
        raise ValueError("The registered WSL distribution is unavailable")
    return matches[0]


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not paper_project._windows_host():
        return review_main(args)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--gateway-distribution")
    parser.add_argument("--config")
    parser.add_argument("--project-id")
    known, remaining = parser.parse_known_args(args)
    if "--help" in remaining or "-h" in remaining:
        try:
            return review_main(["--help"])
        except SystemExit as result:
            if result.code == 0:
                print("\nWindows can use --gateway-distribution to select the existing POSIX Gateway host.")
            raise
    try:
        if not known.config or not known.project_id:
            raise ValueError("--config and --project-id are required")
        unc_path = _unc_configuration(known.config)
        source = known.config if unc_path else _configuration(known.config, known.project_id)
        wsl, names = paper_project._wsl_inventory()
        if not wsl or not names:
            raise ValueError("Use the project's registered WSL or Linux host for protected review operations")
        selected = _distribution(known.config, known.gateway_distribution, names)
        mapped = unc_path or paper_project._wsl_path(wsl, selected, source)
        probe = subprocess.run(
            [wsl, "--distribution", selected, "--exec", "/bin/sh", "-lc", "command -v paper-review-display"],
            capture_output=True, timeout=15,
        )
        executable = paper_project._wsl_text(probe.stdout) if probe.returncode == 0 else ""
        if (not executable.startswith("/") or "\n" in executable
                or str(PurePosixPath(executable)) != executable or ".." in PurePosixPath(executable).parts):
            raise ValueError("Install the same webPaperWriting review CLI on the registered WSL host")
        result = subprocess.run(
            [wsl, "--distribution", selected, "--exec", executable,
             "--config", mapped, "--project-id", known.project_id, *remaining],
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        return result.returncode
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
