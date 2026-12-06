"""Public synthetic coverage for Windows default-encoding package/install paths."""
import json
import hashlib
import errno
import pytest
from pathlib import Path
import zipfile
from management import paper_editor_package as package


def test_package_and_install_text_io_survive_cp1252_defaults(tmp_path, monkeypatch):
    source = tmp_path / "source"
    (source / "agents").mkdir(parents=True)
    (source / "references").mkdir()
    fixture_files = {
        "SKILL.md": "---\nname: paper-editor\n---\n# 合成写作\n[中文说明](references/说明.md)\n",
        "agents/openai.yaml": 'interface:\n  display_name: "合成写作"\n',
        "references/说明.md": "# 资源计划与审阅\n中文内容。\n",
        "references/anti-defensive-writing.md": "---\nname: anti-defensive-writing\n---\n# 合成风格\n",
        "references/anti-defensive-writing-LICENSE.md": "# 合成测试许可\n只用于测试。\n",
    }
    for relative, text in fixture_files.items():
        (source / relative).write_bytes(text.encode("utf-8"))
    cache = source / "scripts/__pycache__"
    cache.mkdir(parents=True)
    (cache / "generated.cpython-312.pyc").write_bytes(b"\0synthetic compiled cache")
    (source / "scripts/legacy.pyc").write_bytes(b"\0synthetic legacy bytecode")
    monkeypatch.setattr(package, "SOURCE", source)
    original_read = Path.read_text
    original_write = Path.write_text

    def ansi_read(path, *args, **kwargs):
        if not args and kwargs.get("encoding") is None:
            kwargs["encoding"] = "cp1252"
        return original_read(path, *args, **kwargs)

    def ansi_write(path, text, *args, **kwargs):
        if not args and kwargs.get("encoding") is None:
            kwargs["encoding"] = "cp1252"
        return original_write(path, text, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", ansi_read)
    monkeypatch.setattr(Path, "write_text", ansi_write)
    manifest = package.source_manifest()
    assert "references/说明.md" in manifest["files"]
    assert set(manifest["files"]) == set(fixture_files)
    standalone = package.package(tmp_path / "standalone")
    assert json.loads((tmp_path / "standalone/package-receipt.json").read_bytes()) == standalone

    with zipfile.ZipFile(standalone["archive"]) as archive:
        assert not any("__pycache__" in name or name.endswith(".pyc") for name in archive.namelist())
        contents = {name: archive.read(name).decode("utf-8")
                    for name in ["plugin.json", ".codex-plugin/plugin.json"]}
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps({
        "plugin": {"plugin_id": "fixture", "current_release_id": "pluginrel_" + "0" * 32},
        "files": [], "contents": contents,
    }, ensure_ascii=False), encoding="utf-8")
    migrated = package.package(tmp_path / "migrated", migration_snapshot=snapshot)
    assert json.loads((tmp_path / "migrated/package-receipt.json").read_bytes()) == migrated

    app_release = "pluginrel_" + "0" * 32
    app_contents = {
        ".codex-plugin/plugin.json": json.dumps({
            "name": "fixture", "version": "1.0.0", "skills": "./skills",
            "apps": ["./.app.json"], "description": "合成连接",
        }, ensure_ascii=False),
        ".app.json": json.dumps({"apps": [{"name": "合成连接"}]}, ensure_ascii=False),
    }
    app_snapshot = tmp_path / "app-snapshot.json"
    app_snapshot.write_text(json.dumps({
        "plugin": {"name": "fixture", "version": "1.0.0",
                   "plugin_id": "fixture", "current_release_id": app_release},
        "files": [{"path": name} for name in app_contents], "contents": app_contents,
    }, ensure_ascii=False), encoding="utf-8")
    overlay = package.app_skill_package(
        tmp_path / "app", snapshot=app_snapshot,
        expected_release_id=app_release, plugin_version="1.0.1",
    )
    assert json.loads((tmp_path / "app/app-skill-package-receipt.json").read_bytes()) == overlay

    installed = tmp_path / "installed"
    assert package.install(installed, backup_root=tmp_path / "backups")["status"] == "installed"
    marker = json.loads((installed / ".paper-editor-generated.json").read_bytes())
    assert marker["files"] == manifest["files"]
    assert not any(path.suffix == ".pyc" or "__pycache__" in path.parts for path in installed.rglob("*"))
    assert package.install(installed, backup_root=tmp_path / "backups")["status"] == "unchanged"
    assert (installed / "references/说明.md").read_text(encoding="utf-8") == fixture_files["references/说明.md"]


def test_install_ignores_runtime_cache_and_legacy_marker_but_preserves_manual_guard(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "SKILL.md").write_bytes(b"---\nname: paper-editor\n---\nSynthetic source.\n")
    monkeypatch.setattr(package, "SOURCE", source)
    target = tmp_path / "installed"
    assert package.install(target, backup_root=tmp_path / "backups")["status"] == "installed"
    cache = target / "scripts/__pycache__/generated.cpython-312.pyc"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"\0generated cache")
    assert package.install(target, backup_root=tmp_path / "backups")["status"] == "unchanged"
    marker = target / ".paper-editor-generated.json"
    old = json.loads(marker.read_bytes())
    old["files"][cache.relative_to(target).as_posix()] = hashlib.sha256(cache.read_bytes()).hexdigest()
    marker.write_bytes(json.dumps(old).encode("utf-8"))
    assert package.install(target, backup_root=tmp_path / "backups")["status"] == "unchanged"
    (target / "author-notes.md").write_bytes(b"Keep the author's independent notes.\n")
    with pytest.raises(ValueError, match="User-edited"):
        package.install(target, backup_root=tmp_path / "backups")
    assert (target / "author-notes.md").read_bytes() == b"Keep the author's independent notes.\n"


@pytest.mark.parametrize("location", ["source", "installed"])
@pytest.mark.parametrize("kind", ["cache_directory", "bytecode_file"])
def test_ignored_cache_names_still_reject_symlinks(tmp_path, monkeypatch, location, kind):
    source = tmp_path / "source"
    source.mkdir()
    (source / "SKILL.md").write_bytes(b"---\nname: paper-editor\n---\nSynthetic source.\n")
    monkeypatch.setattr(package, "SOURCE", source)
    target = tmp_path / "installed"
    if location == "installed":
        package.install(target, backup_root=tmp_path / "backups")
    container = source if location == "source" else target
    outside = tmp_path / "outside"
    if kind == "cache_directory":
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"outside fixture, never copied")
        link = container / "__pycache__"
    else:
        outside.write_bytes(b"outside fixture, never copied")
        link = container / "generated.pyc"
    try:
        link.symlink_to(outside, target_is_directory=(kind == "cache_directory"))
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314 or exc.errno in (errno.EPERM, errno.EACCES):
            pytest.skip("Symlink creation is not permitted on this host")
        raise
    with pytest.raises(ValueError, match="[Ss]ymlink"):
        if location == "source":
            package.source_manifest()
        else:
            package.install(target, backup_root=tmp_path / "backups")
