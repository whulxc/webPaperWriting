"""Fixed isolated figure worker, using IF sandbox/figure receipt patterns.

Python sources are user code, confined to the namespace; only this trusted
worker selects the configured read-only addons mount for Python sources. Source/data hashes are retained by
the caller's source_manifest.json and unmodified snapshot.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


def validate_svg(path):
    return validate_svg_bytes(path.read_bytes())


def validate_svg_bytes(data):
    if len(data) > 16 * 1024**2:
        raise ValueError("SVG exceeds parser input limit")
    lowered = data.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered or b"<?xml-stylesheet" in lowered:
        raise ValueError("SVG entities, doctypes and external stylesheets are forbidden")
    root = ET.fromstring(data)
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("SVG root element required")
    for element in root.iter():
        if element.tag.split("}")[-1].lower() in {"script", "foreignobject", "image", "feimage", "iframe", "object", "embed",
                                                        "audio", "video", "animate", "animatemotion", "animatetransform", "set", "discard"}:
            raise ValueError("SVG scripts, embedded documents and external images are forbidden")
        values = list(element.attrib.values()) + ([element.text] if element.text else [])
        for key, value in element.attrib.items():
            if key.lower().split("}")[-1].startswith("on"):
                raise ValueError("SVG event handlers are forbidden")
            if key.split("}")[-1].lower() in {"href", "src"} and not value.startswith("#"):
                raise ValueError("SVG external references are forbidden")
        for value in values:
            if "\\" in value:
                raise ValueError("Escaped SVG CSS/resource values are forbidden")
            if re.search(r"@import", value, re.I):
                raise ValueError("SVG external resources are forbidden")
            for reference in re.findall(r"url\s*\((.*?)\)", value, re.I):
                if not reference.strip(" \t\r\n\"'").startswith("#"):
                    raise ValueError("SVG external CSS resources are forbidden")
    return root


def read_native_package(path):
    # /code is the read-only trusted package mount. Keep relative imports inside
    # its native OOXML validator working without adding the input to sys.path.
    if "paper_studio" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "paper_studio", "/code/__init__.py", submodule_search_locations=["/code"])
        package = importlib.util.module_from_spec(spec)
        sys.modules["paper_studio"] = package
        spec.loader.exec_module(package)
    from paper_studio.pptx.document import read_package
    return read_package(path)


def reject_json_constant(value):
    raise ValueError("Nonfinite JSON constant: " + value)


def main(request):
    work = Path("/work")
    source = Path("/input") / request["source_path"]
    if not source.is_file():
        raise FileNotFoundError("Figure source missing")
    for data in request.get("data_paths", []):
        if not (Path("/input") / data).is_file():
            raise FileNotFoundError("Figure data missing: " + data)
    runtime = runpy.run_path("/code/figures/runtime.py")["inventory"]()
    engine = request["engine"]
    before = set(work.rglob("*"))
    if engine == "python":
        # The fixed launcher adds only the configured read-only addon mount;
        # -I continues to exclude inherited PYTHONPATH and input-local modules.
        # Input cwd is read-only and PAPER_OUTPUT_DIR is the sole output mount.
        subprocess.run([sys.executable, "-I", "-B", "/code/figures/python_source.py", str(source)],
                       check=True, stdin=subprocess.DEVNULL, cwd="/input")
    elif engine == "svg":
        validate_svg(source)
        if Path("/opt/addons").is_dir():
            sys.path.insert(0, "/opt/addons")
        try:
            import cairosvg
        except ImportError as exc:
            raise RuntimeError("SVG conversion requires CairoSVG in configured isolated python_addons") from exc
        shutil.copyfile(source, work / "figure.svg")
        # Validation rejects all external resources before CairoSVG parsing;
        # network and host paths are independently inaccessible in this namespace.
        cairosvg.svg2pdf(bytestring=source.read_bytes(), write_to=str(work / "figure.pdf"), unsafe=False)
        cairosvg.svg2png(bytestring=source.read_bytes(), write_to=str(work / "figure.png"), unsafe=False)
    elif engine == "pptx":
        # The unchanged source is validated before it becomes a native candidate.
        read_native_package(source)
        shutil.copyfile(source, work / "figure.pptx")
    else:
        module = runpy.run_path("/code/latex/worker.py")
        module["main"]({"tex_path": request["source_path"], "build_profile": "xelatex", "use_latexmk": True})
    artifacts = []
    graphical_extensions = {".png", ".jpg", ".jpeg", ".pdf", ".svg", ".pptx"}
    source_extensions = {".json", ".csv", ".py", ".tex", ".tikz", ".txt", ".npz", ".npy", ".zip"}
    reserved_names = {"figure.json", "execution.json", "request.json", "source_manifest.json", "stdout.log", "fontconfig.xml"}
    inspect_pdf = runpy.run_path("/code/pdf/worker.py")["inspect_pdf"]
    for path in sorted(set(work.rglob("*")) - before):
        if (not path.is_file() or (path.parent == work and path.name in reserved_names)
                or any(part.startswith(".") for part in path.relative_to(work).parts)
                or path.suffix.lower() not in graphical_extensions | source_extensions):
            continue
        metadata = {}
        if path.suffix.lower() == ".svg":
            # Matplotlib emits this fixed SVG 1.1 declaration. Remove its
            # external DTD reference without changing graphic elements; all
            # other declarations/entities continue to fail validation.
            original = path.read_bytes()
            sanitized = re.sub(br'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1\.1//EN"\s+"http://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd">', b'', original)
            if sanitized != original:
                path.write_bytes(sanitized)
            root = validate_svg(path)
            metadata = {"width": root.get("width"), "height": root.get("height"), "viewBox": root.get("viewBox"),
                        "font_policy": "inspect source; text may depend on installed fonts",
                        "standard_svg11_doctype_removed": sanitized != original}
        elif path.suffix.lower() == ".pdf":
            metadata = inspect_pdf(path)
        elif path.suffix.lower() == ".pptx":
            raw, parts = read_native_package(path)
            metadata = {"format": "native-pptx", "package_validated": True,
                        "package_parts": len(parts), "render_status": "not_rendered",
                        "windows_powerpoint_render_required": True}
        elif path.suffix.lower() == ".json":
            json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_json_constant)
            metadata = {"format": "json", "role": "data-or-provenance"}
        elif path.suffix.lower() in source_extensions:
            metadata = {"role": "data-or-source"}
        else:
            from PIL import Image
            with Image.open(path) as image:
                metadata = {"pixels": list(image.size), "mode": image.mode, "dpi": image.info.get("dpi")}
        artifacts.append({"path": path.relative_to(work).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "metadata": metadata})
    if not any(Path(item["path"]).suffix.lower() in graphical_extensions for item in artifacts):
        raise RuntimeError("Figure script produced no PDF, PNG, JPEG, SVG or native PPTX artifacts")
    result = {"runtime": runtime, "input_source_path": request["source_path"],
              "input_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "source_manifest": "source_manifest.json",
              "status": "completed", "engine": engine, "artifacts": artifacts, "parameters": request.get("parameters", {}),
              "data_paths": request.get("data_paths", []), "visual_status": "not_reviewed",
              "scientific_status": "source and data preserved; transformations require scientific review"}
    (work / "figure.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[1]).read_text()))
