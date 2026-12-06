"""Record the exact isolated scientific runtime without executing package hooks."""
import hashlib
import importlib.metadata
from pathlib import Path
import platform
import sys

# Release intent. A build receipt also reports its actual resolved versions and
# their distribution RECORD hashes, allowing mismatches to be seen explicitly.
PINNED_DEPENDENCIES = {
    "numpy": "2.5.1", "matplotlib": "3.11.1", "scipy": "1.18.0",
    "pandas": "3.0.5", "Pillow": "12.3.0", "python-pptx": "1.0.2",
    "lxml": "6.1.3", "CairoSVG": "2.8.2", "PyMuPDF": "1.28.2",
    "XlsxWriter": "3.3.1",
}


ADDON_OVERRIDES = {"Pillow": "13.0.0"}


def inventory():
    paths = list(sys.path)
    addons = Path("/opt/addons")
    if addons.is_dir():
        paths.insert(0, str(addons))
    distributions = {}
    for dist in importlib.metadata.distributions(path=paths):
        name = dist.metadata.get("Name", "").lower().replace("_", "-")
        distributions.setdefault(name, dist)
    pins = {**PINNED_DEPENDENCIES, **(ADDON_OVERRIDES if addons.is_dir() else {})}
    packages = []
    for name, expected in pins.items():
        dist = distributions.get(name.lower().replace("_", "-"))
        item = {"name": name, "pinned_version": expected, "available": dist is not None}
        if dist is not None:
            record = dist.read_text("RECORD")
            item.update(
                version=dist.version, matches_pin=dist.version == expected,
                distribution_record_sha256=hashlib.sha256(record.encode()).hexdigest() if record else None,
            )
        packages.append(item)
    mismatches = [item for item in packages if item["available"] and not item["matches_pin"]]
    if mismatches:
        detail = ", ".join(item["name"] + "==" + item["version"] + " (required " + item["pinned_version"] + ")" for item in mismatches)
        raise RuntimeError("Scientific figure dependency lock mismatch: " + detail)
    return {
        "dependency_lock_status": "verified",
        "dependency_lock_source": "figures/runtime.py",
        "dependency_lock_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "schema": "paper-studio.figure-runtime.v1",
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.system(),
        "python_isolated": bool(sys.flags.isolated),
        "addon_mount": "/opt/addons" if addons.is_dir() else None,
        "addon_site_hooks_executed": False,
        "packages": packages,
    }

