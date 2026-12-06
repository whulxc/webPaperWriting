"""Private per-project ChatGPT targets and compare-and-set routing regressions."""
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from management import paper_chat_target as target
from management import paper_project as project
from management import paper_research_project as research
from paper_studio.security.policy import StudioError

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"
THIRD = "33333333-3333-4333-8333-333333333333"


def create(tmp_path, monkeypatch, name="study", private=None):
    monkeypatch.setattr(project, "toolchain_status", lambda *args: {})
    root = tmp_path / name
    root.mkdir()
    (root / "results.csv").write_text("value\n1\n")
    result = project.setup(project_root=str(root), project_id=name,
                           state_root=str(private or tmp_path / (name + "-private")),
                           connection_name="same display name", gateway_host="local-materials")
    cfg_path = Path(result["connection"]["config_path"])
    cfg = json.loads(cfg_path.read_bytes())
    cfg["binding_lifecycle"]["state"] = "bound"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    return root / "PaperWriting", cfg_path


@pytest.fixture
def paper(tmp_path, monkeypatch):
    return create(tmp_path, monkeypatch)


def save(paper, thread_id=FIRST, title="精确会话标题", **kwargs):
    return target.chat_target(paper_root=str(paper), thread_id=thread_id, title=title, **kwargs)


def hashes(root):
    return {str(path.relative_to(root)): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob("*") if path.is_file()}


def test_inspect_is_read_only_and_saving_stays_outside_source(paper):
    root, _ = paper
    before = hashes(root.parent)
    result = target.chat_target(paper_root=str(root))
    assert result["status"] == "not_configured"
    assert not Path(result["routing_path"]).exists()
    assert hashes(root.parent) == before
    saved = save(root)
    assert saved["target"] == {"source": "chatgpt", "thread_id": FIRST, "title": "精确会话标题"}
    assert saved["message_sent"] is False
    assert not Path(saved["routing_path"]).is_relative_to(root.parent)
    raw = json.loads(Path(saved["routing_path"]).read_bytes())
    assert "credentials" not in raw
    if os.name != "nt":
        assert Path(saved["routing_path"]).stat().st_mode & 0o077 == 0
    assert hashes(root.parent) == before
    stamp = hashes(Path(saved["routing_path"]).parent)
    assert target.chat_target(paper_root=str(root))["target"] == saved["target"]
    assert hashes(Path(saved["routing_path"]).parent) == stamp
    assert save(root) == saved
    assert hashes(Path(saved["routing_path"]).parent) == stamp


def test_same_named_chats_and_shared_private_root_remain_project_isolated(tmp_path, monkeypatch):
    shared = tmp_path / "private"
    one, first_config = create(tmp_path, monkeypatch, "first-project")
    two, second_config = create(tmp_path, monkeypatch, "second-project")
    for config in (first_config, second_config):
        value = json.loads(config.read_bytes())
        value["state_root"] = str(shared)
        config.write_text(json.dumps(value))
    a = save(one, FIRST, "同名 Chat")
    b = save(two, SECOND, "同名 Chat")
    assert a["routing_path"] != b["routing_path"]
    assert target.chat_target(paper_root=str(one))["target"]["thread_id"] == FIRST
    assert target.chat_target(paper_root=str(two))["target"]["thread_id"] == SECOND


def test_replacement_and_clear_require_the_actual_previous_id(paper):
    root, _ = paper
    initial = save(root)
    path = Path(initial["routing_path"])
    before = path.read_bytes()
    for expected in (None, SECOND):
        with pytest.raises(StudioError) as caught:
            save(root, SECOND, expected_thread_id=expected)
        assert caught.value.code == "CHAT_TARGET_CHANGED"
        assert path.read_bytes() == before
    replaced = save(root, SECOND, expected_thread_id=FIRST)
    assert replaced["target"]["thread_id"] == SECOND
    with pytest.raises(StudioError):
        target.chat_target(paper_root=str(root), clear=True, expected_thread_id=FIRST)
    assert path.exists()
    cleared = target.chat_target(paper_root=str(root), clear=True, expected_thread_id=SECOND)
    assert cleared["status"] == "not_configured"
    assert not path.exists()


def test_two_concurrent_updates_cannot_both_replace_the_same_old_chat(paper):
    root, _ = paper
    save(root)
    def attempt(identity):
        try:
            return save(root, identity, expected_thread_id=FIRST)["target"]["thread_id"]
        except StudioError as error:
            return error.code
        except Exception as error:
            return getattr(error, "code", type(error).__name__)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, (SECOND, THIRD)))
    winners = set(results) & {SECOND, THIRD}
    assert len(winners) == 1
    assert target.chat_target(paper_root=str(root))["target"]["thread_id"] in winners


def test_changed_connection_invalidates_old_target_and_requires_explicit_cas(paper):
    root, cfg_path = paper
    saved = save(root)
    cfg = json.loads(cfg_path.read_bytes())
    cfg["binding_lifecycle"]["generation"] = "a" * 64
    cfg_path.write_text(json.dumps(cfg))
    result = target.chat_target(paper_root=str(root))
    assert result["status"] == "stale" and result["target"] is None
    assert result["expected_thread_id"] == FIRST
    with pytest.raises(StudioError):
        save(root, SECOND)
    assert save(root, SECOND, expected_thread_id=FIRST)["status"] == "configured"
    cfg["binding_lifecycle"]["state"] = "unbound"
    cfg_path.write_text(json.dumps(cfg))
    with pytest.raises(StudioError) as caught:
        save(root, THIRD, expected_thread_id=SECOND)
    assert caught.value.code == "PROJECT_UNBOUND"
    assert Path(saved["routing_path"]).exists()


@pytest.mark.parametrize("lifecycle", [True, False])
def test_publication_only_updates_preserve_new_routes_without_rewriting_them(paper, lifecycle):
    root, config = paper
    cfg = json.loads(config.read_bytes())
    if not lifecycle:
        cfg.pop("binding_lifecycle")
        config.write_text(json.dumps(cfg))
    saved = save(root)
    path = Path(saved["routing_path"])
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    cfg = json.loads(config.read_bytes())
    cfg["extension_version"] = "2.0.0"
    cfg.setdefault("release", {}).update(version="2.0.0", release_id="release-two",
                                          manifest_path="/published/new-manifest.json",
                                          manifest_sha256="a" * 64)
    config.write_text(json.dumps(cfg, sort_keys=True, indent=2))
    result = target.chat_target(paper_root=str(root))
    assert result["status"] == "configured" and result["target"] == saved["target"]
    assert save(root) == result
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("field,value", [
    ("server_url", "http://127.0.0.1:19999"),
    ("admitted_tools", ["paper_runtime_status", "paper_capabilities"]),
    ("chat_file_delivery", "drive_links_only"),
    ("future_authorization_option", {"enabled": True}),
])
def test_full_authority_and_unknown_configuration_changes_still_invalidate_routes(paper, field, value):
    root, config = paper
    saved = save(root)
    route = Path(saved["routing_path"])
    before = route.read_bytes()
    cfg = json.loads(config.read_bytes())
    cfg[field] = value
    config.write_text(json.dumps(cfg))
    result = target.chat_target(paper_root=str(root))
    assert result["status"] == "stale" and result["target"] is None
    assert result["expected_thread_id"] == FIRST
    assert route.read_bytes() == before


def test_unknown_release_fields_are_not_discarded_as_publication_labels(paper):
    root, config = paper
    cfg = json.loads(config.read_bytes())
    cfg.setdefault("release", {})["future_authority"] = {"enabled": False}
    config.write_text(json.dumps(cfg))
    save(root)
    cfg["release"]["future_authority"]["enabled"] = True
    config.write_text(json.dumps(cfg))
    assert target.chat_target(paper_root=str(root))["status"] == "stale"


def test_unexpected_release_metadata_types_remain_in_authority_digest(paper):
    root, config = paper
    save(root)
    cfg = json.loads(config.read_bytes())
    cfg.setdefault("release", {})["manifest_path"] = {"unexpected": "configuration"}
    config.write_text(json.dumps(cfg))
    assert target.chat_target(paper_root=str(root))["status"] == "stale"


def test_duplicate_config_fields_cannot_produce_routing_authority_evidence(paper):
    root, config = paper
    saved = save(root)
    route = Path(saved["routing_path"])
    before = route.read_bytes()
    cfg = json.loads(config.read_bytes())
    raw = json.dumps(cfg)
    config.write_text(raw[:-1] + ', "project_id": ' + json.dumps(cfg["project_id"]) + '}')
    with pytest.raises(StudioError) as caught:
        target.chat_target(paper_root=str(root))
    assert caught.value.code == "CONFIG_INVALID" and route.read_bytes() == before


def test_legacy_records_remain_revision_strict_until_same_target_cas_upgrades_them(paper):
    root, config = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    record = json.loads(path.read_bytes())
    for key in target.IDENTITY_EVIDENCE_FIELDS:
        record["identity"].pop(key)
    path.write_text(json.dumps(record))
    assert target.chat_target(paper_root=str(root))["status"] == "configured"
    legacy = path.read_bytes()
    assert save(root)["status"] == "configured" and path.read_bytes() == legacy
    cfg = json.loads(config.read_bytes())
    cfg["extension_version"] = "3.0.0"
    config.write_text(json.dumps(cfg))
    assert target.chat_target(paper_root=str(root))["status"] == "stale"
    with pytest.raises(StudioError) as caught:
        save(root)
    assert caught.value.code == "CHAT_TARGET_CHANGED" and path.read_bytes() == legacy
    assert save(root, expected_thread_id=FIRST)["status"] == "configured"
    upgraded = json.loads(path.read_bytes())["identity"]
    assert target.IDENTITY_EVIDENCE_FIELDS <= upgraded.keys()
    cfg["extension_version"] = "3.0.1"
    config.write_text(json.dumps(cfg))
    assert target.chat_target(paper_root=str(root))["status"] == "configured"


def test_authority_digest_requires_the_actual_bytes_of_the_validated_revision(paper, monkeypatch):
    root, config = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    before = path.read_bytes()
    original = target.load_config
    def raced_load(location):
        cfg = original(location)
        changed = json.loads(config.read_bytes())
        changed["extension_version"] = "raced-release"
        config.write_text(json.dumps(changed))
        return cfg
    monkeypatch.setattr(target, "load_config", raced_load)
    with pytest.raises(StudioError) as caught:
        target.chat_target(paper_root=str(root))
    assert caught.value.code == "CONFIG_CHANGED" and path.read_bytes() == before


def test_partial_legacy_summary_cannot_establish_authority_compatibility(paper):
    root, _ = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    record = json.loads(path.read_bytes())
    record["identity"].pop("binding_generation_source")
    path.write_text(json.dumps(record))
    assert target.chat_target(paper_root=str(root))["status"] == "stale"


def test_setup_contract_and_override_mismatches_are_rejected_before_writing(paper, tmp_path):
    root, config = paper
    with pytest.raises(StudioError) as caught:
        target.chat_target(paper_root=str(root), connection_config=str(tmp_path / "elsewhere.json"))
    assert caught.value.code == "PROJECT_DENIED"
    contract_path = root / "PROJECT.yaml"
    contract = json.loads(contract_path.read_bytes())
    contract["project_id"] = "different-project"
    contract_path.write_text(json.dumps(contract))
    with pytest.raises(StudioError) as caught:
        save(root)
    assert caught.value.code == "PROJECT_DENIED"
    assert not (config.parent / "state/chat-targets").exists()


def test_legacy_contract_uses_explicit_existing_configuration(paper):
    root, config = paper
    (root / "PROJECT_SETUP.json").unlink()
    with pytest.raises(StudioError) as caught:
        target.chat_target(paper_root=str(root))
    assert caught.value.code == "INVALID_ARGUMENT"
    assert save(root, connection_config=str(config))["status"] == "configured"


def test_private_state_cannot_be_moved_inside_research_or_above_it(paper):
    root, config = paper
    cfg = json.loads(config.read_bytes())
    for state in (root / "private", root.parent.parent):
        cfg["state_root"] = str(state)
        config.write_text(json.dumps(cfg))
        with pytest.raises(StudioError) as caught:
            save(root)
        assert caught.value.code in {"CONFIG_INVALID", "CHAT_TARGET_PRIVATE_ROOT_REQUIRED"}


def test_atomic_write_failure_preserves_old_route(paper, monkeypatch):
    root, _ = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    before = path.read_bytes()
    def failure(*args, **kwargs):
        raise OSError("simulated disk failure")
    monkeypatch.setattr(target, "_atomic", failure)
    with pytest.raises(OSError):
        save(root, SECOND, expected_thread_id=FIRST)
    assert path.read_bytes() == before
    assert not (path.parent / ".target.lock").exists()


@pytest.mark.parametrize("options", [
    {"thread_id": "bad", "title": "title"},
    {"thread_id": FIRST}, {"title": "title"},
    {"thread_id": FIRST, "title": "bad\nname"},
    {"thread_id": FIRST, "title": "name", "clear": True},
    {"expected_thread_id": FIRST},
])
def test_invalid_inputs_do_not_create_state(paper, options):
    root, cfg = paper
    with pytest.raises(StudioError):
        target.chat_target(paper_root=str(root), **options)
    assert not (cfg.parent / "state/chat-targets").exists()


def test_cli_query_and_standalone_status_work_without_browser(paper, tmp_path, monkeypatch, capsys):
    root, _ = paper
    assert project.main(["chat-target", "--paper-root", str(root)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["result"]["status"] == "not_configured"
    study = tmp_path / "standalone"
    study.mkdir()
    monkeypatch.setattr(project, "_windows_host", lambda: False)
    created = research.research_setup(project_root=str(study), project_id="standalone",
                                     state_root=str(tmp_path / "standalone-private"))
    monkeypatch.setattr(project, "toolchain_status", lambda *args: {})
    inspected = project.status(connection_config=created["config_path"])
    assert "research-analysis/literature/CURRENT.json" in inspected["chat_prompt"]


def test_windows_wsl_forward_keeps_chat_text_literal_and_uses_owner(monkeypatch, tmp_path):
    from paper_studio.references import library_host as host
    paper = tmp_path / "PaperWriting"
    paper.mkdir()
    (paper / "PROJECT.yaml").write_text(json.dumps({"paper_writing_root": "/workspace/study/PaperWriting"}))
    (paper / "PROJECT_SETUP.json").write_text(json.dumps({"connection_config": "/private/config.json"}))
    monkeypatch.setattr(target, "_windows_host", lambda: True)
    monkeypatch.setattr(host, "_distro", lambda value: "Ubuntu")
    monkeypatch.setattr(host, "_distribution", lambda values: "Ubuntu")
    monkeypatch.setattr(host, "_translate", lambda arguments, cwd, distro: arguments)
    monkeypatch.setattr(host.shutil, "which", lambda command: "wsl.exe")
    calls = []
    monkeypatch.setattr(target.subprocess, "run", lambda command, **kwargs:
                        (calls.append(command) or subprocess.CompletedProcess(command, 0)))
    assert target.dispatch(["chat-target", "--paper-root", str(paper),
                            "--thread-id", FIRST, "--title", "literal \"quoted\" $name"]) == 0
    command = calls[0]
    assert command[:3] == ["wsl.exe", "--distribution", "Ubuntu"]
    assert json.loads(command[-1])[-1] == 'literal "quoted" $name'
    assert "--exec" in command and target.WORKER in command


def test_owner_worker_imports_source_checkout_and_uses_original_args(tmp_path):
    root = tmp_path / "source"
    package = root / "management"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "paper_project.py").write_text(
        "import json\ndef main(args):\n print(json.dumps(args))\n return 0\n")
    result = subprocess.run([sys.executable, "-I", "-B", "-c", target.WORKER,
                             str(root), json.dumps(["chat-target", "--title", "你好 $name"])],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["chat-target", "--title", "你好 $name"]

def test_cross_project_route_cannot_be_disclosed_or_inherited(paper):
    root, _ = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    record = json.loads(path.read_bytes())
    record["identity"]["project_id"] = "unrelated-project"
    path.write_text(json.dumps(record), encoding="utf-8")
    before = path.read_bytes()
    for options in ({}, {"thread_id": SECOND, "title": "new", "expected_thread_id": FIRST},
                    {"clear": True, "expected_thread_id": FIRST}):
        with pytest.raises(StudioError) as caught:
            target.chat_target(paper_root=str(root), **options)
        assert caught.value.code == "CHAT_TARGET_PROJECT_MISMATCH"
        assert path.read_bytes() == before


def test_clearing_an_absent_target_is_a_read_only_idempotent_noop(paper):
    root, cfg = paper
    for options in ({}, {"expected_thread_id": FIRST}):
        result = target.chat_target(paper_root=str(root), clear=True, **options)
        assert result["status"] == "not_configured" and result["target"] is None
    state = cfg.parent / "state/chat-targets"
    assert not state.exists()


def test_changed_config_during_lock_fails_before_route_write(paper, monkeypatch):
    from contextlib import contextmanager
    root, config = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    before = path.read_bytes()
    @contextmanager
    def changed_lock(location):
        cfg = json.loads(config.read_bytes())
        cfg["binding_lifecycle"]["generation"] = "b" * 64
        config.write_text(json.dumps(cfg))
        yield
    monkeypatch.setattr(target, "_lock", changed_lock)
    with pytest.raises(StudioError) as caught:
        save(root, SECOND, expected_thread_id=FIRST)
    assert caught.value.code == "CONFIG_CHANGED"
    assert path.read_bytes() == before


def test_damaged_routing_json_is_rejected_without_overwrite(paper):
    root, _ = paper
    saved = save(root)
    path = Path(saved["routing_path"])
    path.write_text('{"schema": "bad"}')
    before = path.read_bytes()
    for options in ({}, {"thread_id": SECOND, "title": "new", "expected_thread_id": FIRST}):
        with pytest.raises(StudioError) as caught:
            target.chat_target(paper_root=str(root), **options)
        assert caught.value.code == "CHAT_TARGET_INVALID"
        assert path.read_bytes() == before

def test_manual_chat_opener_creates_distinct_project_neutral_links(tmp_path):
    import re
    from urllib.parse import parse_qs, urlsplit
    from management import paper_editor_package

    opener = paper_editor_package.SOURCE / "scripts" / "chat_opener.py"
    command = [sys.executable, "-I", "-B", str(opener)]
    greetings = set()
    for _ in range(2):
        result = subprocess.run(command, cwd=tmp_path, capture_output=True,
                                text=True, check=True, timeout=10)
        value = json.loads(result.stdout)
        assert set(value) == {"opening_text", "url"}
        greeting = value["opening_text"]
        assert re.fullmatch(r"Hi WPCHAT-[0-9a-f]{12}", greeting)
        address = urlsplit(value["url"])
        assert (address.scheme, address.netloc, address.path, address.fragment) == (
            "https", "chatgpt.com", "/", "")
        assert parse_qs(address.query) == {"q": [greeting], "hints": ["search"], "ref": ["ext"]}
        greetings.add(greeting)
    assert len(greetings) == 2
    assert list(tmp_path.iterdir()) == []


def test_manual_chat_opener_rejects_private_input_without_echoing_it(tmp_path):
    from management import paper_editor_package

    opener = paper_editor_package.SOURCE / "scripts" / "chat_opener.py"
    private_text = "example-private-project-question"
    result = subprocess.run([sys.executable, "-I", "-B", str(opener), private_text],
                            cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert result.stdout == "" and private_text not in result.stderr
    assert list(tmp_path.iterdir()) == []

