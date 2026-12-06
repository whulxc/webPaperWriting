"""A fresh installation includes usable, scoped adapters without user skills."""
import hashlib
import json
from pathlib import Path

import pytest

from paper_studio.references import corpus_runtime, library_sources
from paper_studio.references.engines import paperqa_native, zotero_native


def test_fresh_home_finds_adapters_inside_the_installed_package(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "empty-home")
    for name in ("PAPERQA_ENGINE_SCRIPTS", "PAPERQA_RUNTIME_CONFIG", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    found = corpus_runtime.discover_scripts()
    assert found == Path(paperqa_native.__file__).parent
    assert library_sources._engine({}) == found
    assert (found / "zotero_native.py").is_file()


def test_bundled_adapter_exposes_only_offline_retrieval_and_verified_public_asset():
    assert callable(paperqa_native.prepare_cached_query)
    assert not hasattr(paperqa_native, "answer_prepared")
    assert paperqa_native.TOKENIZER_NAME == hashlib.sha1(paperqa_native.TOKENIZER_URL.encode()).hexdigest()
    assert len(paperqa_native.TOKENIZER_SHA256) == 64
    assert paperqa_native.PINNED_VERSION == "2026.8.12"
    assert "codex-runtime" not in str(paperqa_native.DEFAULT_TOKENIZER_DIR)


def test_bundled_full_dependency_lock_is_plain_and_pins_the_observed_packages():
    path = Path(paperqa_native.__file__).with_name("requirements-paperqa-2026.8.12-linux-py312.txt")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert "paper-qa==2026.8.12" in lines and "paper-qa-pypdf==2026.8.12" in lines
    assert "pypdf==6.21.4" in lines
    assert all("==" in line and "://" not in line and " @ " not in line for line in lines if line)


class Response:
    status = 200
    def __init__(self, url, payload, *, total=None):
        self.url, self.payload = url, payload
        self.headers = {"Zotero-Server-ID": "fixture-server"}
        if total is not None:
            self.headers["Total-Results"] = str(total)
    def geturl(self):
        return self.url
    def read(self, limit):
        return json.dumps(self.payload).encode()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


class Opener:
    def __init__(self):
        self.requests = []
    def open(self, request, timeout):
        self.requests.append(request)
        if request.full_url.endswith("/api/"):
            return Response(request.full_url, {})
        row = {"key": "ITEM0001", "version": 1, "data": {"itemType": "journalArticle",
               "title": "Selected library fixture", "collections": ["COLL0001"]}}
        return Response(request.full_url, [row], total=1)


def test_bundled_zotero_reader_completes_the_selected_collection():
    opener = Opener()
    reader = zotero_native.Reader(["COLL0001"], opener=opener)
    reader.get("/api/")
    rows, complete = reader.pages("/api/users/0/collections/COLL0001/items/top",
                                   {"itemType": zotero_native.BIBLIOGRAPHIC_TYPES})
    assert complete and rows[0]["key"] == "ITEM0001" and reader.server_id == "fixture-server"
    assert all(request.get_method() == "GET" for request in opener.requests)
    assert opener.requests[-1].get_header("Zotero-server-id") == "fixture-server"


@pytest.mark.parametrize("route,params,method", [
    ("/api/users/0/items", {}, "GET"),
    ("/api/users/0/collections/OTHER001/items/top", {"itemType": zotero_native.BIBLIOGRAPHIC_TYPES}, "GET"),
    ("/api/users/0/items/ITEM0001/children", {"itemType": "attachment"}, "GET"),
    ("/api/users/0/collections/COLL0001", {}, "POST"),
])
def test_bundled_zotero_refuses_broad_or_unapproved_routes(route, params, method):
    opener = Opener()
    reader = zotero_native.Reader(["COLL0001"], opener=opener)
    with pytest.raises(ValueError):
        reader.get(route, params, method)
    assert opener.requests == []


def test_bundled_native_preparation_blocks_network_and_model_requests():
    with paperqa_native.no_network() as network:
        import socket
        with pytest.raises(RuntimeError, match="NETWORK_FORBIDDEN"):
            socket.create_connection(("unselected.invalid", 443))
    assert network["attempts"] == 1
