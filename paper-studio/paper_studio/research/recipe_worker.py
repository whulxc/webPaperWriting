"""Fixed launcher for one administrator-pinned analysis script."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main(request_path):
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    script = Path("/input/recipe.py")
    if script.stat().st_size > 1024 * 1024:
        raise ValueError("Analysis script exceeds 1 MiB")
    if hashlib.sha256(script.read_bytes()).hexdigest() != request["script_sha256"]:
        raise ValueError("Pinned analysis script differs from its snapshot")
    output = Path("/work/artifacts")
    output.mkdir(mode=0o700, exist_ok=False)
    subprocess.run([sys.executable, "-I", "-B", str(script), "--input", "/input/data",
                    "--output", str(output)], cwd=output, check=True)


if __name__ == "__main__":
    main(sys.argv[1])
