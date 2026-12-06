"""Trusted entry point for an isolated figure source and approved read-only addons.

The fresh interpreter retains -I.  Only /opt/addons, a provider-configured
read-only namespace mount, is added.  .pth files and input-local modules are
never added to the import search path.
"""
from pathlib import Path
import runpy
import sys


def main():
    source = Path(sys.argv[1])
    if not source.is_absolute() or not source.is_relative_to("/input") or not source.is_file():
        raise ValueError("Expected an existing immutable /input figure source")
    addons = Path("/opt/addons")
    if addons.is_dir():
        sys.path.insert(0, str(addons))
    sys.argv = [str(source), *sys.argv[2:]]
    runpy.run_path(str(source), run_name="__main__")


if __name__ == "__main__":
    main()

