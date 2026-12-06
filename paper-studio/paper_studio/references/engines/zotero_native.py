"""Bounded GET-only Zotero Desktop reader for explicitly selected collections.

Adapted from the webPaperWriting author's literature-research/zotero_native.py.
API contract follows Zotero Local API v3. All requests remain on loopback.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


KEY = r"[A-Z0-9]{8}"
BASE = "http://127.0.0.1:23119"
BIBLIOGRAPHIC_TYPES = " || ".join((
    "journalArticle", "conferencePaper", "preprint", "book", "bookSection", "thesis", "report",
    "webpage", "document", "manuscript", "presentation", "patent", "computerProgram", "dataset",
    "standard", "encyclopediaArticle", "magazineArticle", "newspaperArticle",
))


def assert_local_library(library):
    if (not isinstance(library, dict) or library.get("type") != "user"
            or type(library.get("local_id")) is not int or library["local_id"] != 0
            or set(library) - {"type", "local_id", "server_id_sha256"}):
        raise ValueError("ONLY_LOCAL_USER_ZERO_SUPPORTED")


def collection_view(raw):
    data = raw.get("data", raw)
    return {"key": raw.get("key", data.get("key")), "name": data.get("name"),
            "parent_key": data.get("parentCollection") or None, "version": raw.get("version", data.get("version"))}


def safe_item(raw):
    data = raw.get("data", raw)
    fields = ("itemType", "title", "DOI", "url", "extra", "creators", "date", "publicationTitle",
              "proceedingsTitle", "collections", "tags", "citationKey")
    result = {"key": raw.get("key", data.get("key")), "version": raw.get("version", data.get("version")),
              "data": {key: deepcopy(data[key]) for key in fields if key in data}}
    result["source_metadata_sha256"] = hashlib.sha256(
        json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        raise ValueError("REDIRECT_REJECTED")


class Reader:
    def __init__(self, roots, base=BASE, max_requests=250, opener=None, selected=None):
        parsed = urlsplit(base)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.port != 23119 or parsed.path or parsed.query or parsed.fragment
                or parsed.username or parsed.password):
            raise ValueError("LOOPBACK_PORT_23119_REQUIRED")
        if not roots or any(not isinstance(key, str) or not re.fullmatch(KEY, key) for key in roots):
            raise ValueError("EXPLICIT_ROOT_KEYS_REQUIRED")
        if type(max_requests) is not int or not 1 <= max_requests <= 1000:
            raise ValueError("REQUEST_CAP_REQUIRED")
        self.base, self.max_requests = base, max_requests
        self.collections, self.parents = set(roots), set()
        self.opener = opener or build_opener(ProxyHandler({}), NoRedirect())
        self.server_id, self.reads = None, []

    def get(self, route, params=None, method="GET"):
        if method != "GET":
            raise ValueError("WRITES_DISABLED")
        params = dict(params or {})
        if set(params) - {"limit", "start", "format", "itemType"} or params.get("format", "json") != "json":
            raise ValueError("QUERY_NOT_ALLOWED")
        for name, maximum in (("limit", 2000), ("start", 100000)):
            if name in params and (type(params[name]) is not int or not 0 <= params[name] <= maximum):
                raise ValueError("QUERY_NOT_ALLOWED")
        collection = re.fullmatch(r"/api/users/0/collections/(" + KEY + r")(?:/(items/top))?", route)
        child = re.fullmatch(r"/api/users/0/items/(" + KEY + r")/children", route)
        allowed = route == "/api/" and not params
        if collection:
            allowed = collection[1] in self.collections and (
                not collection[2] and not params or collection[2] and params.get("itemType") == BIBLIOGRAPHIC_TYPES)
        if child:
            allowed = child[1] in self.parents and params.get("itemType") == "attachment"
        if not allowed:
            raise ValueError("OUT_OF_SCOPE_ROUTE")
        if len(self.reads) >= self.max_requests:
            raise ValueError("REQUEST_CAP_REACHED")
        url = self.base + route + ("?" + urlencode(params) if params else "")
        headers = {"Zotero-API-Version": "3"}
        if self.server_id:
            headers["Zotero-Server-ID"] = self.server_id
        with self.opener.open(Request(url, headers=headers), timeout=20) as response:
            if response.geturl() != url or response.status != 200:
                raise ValueError("UNEXPECTED_LOCAL_API_RESPONSE")
            raw = response.read(8_000_001)
            if len(raw) > 8_000_000:
                raise ValueError("RESPONSE_TOO_LARGE")
            returned = {key.lower(): value for key, value in response.headers.items()}
        identity = returned.get("zotero-server-id")
        if self.server_id and identity != self.server_id:
            raise ValueError("SERVER_ID_CHANGED")
        self.server_id = identity or self.server_id
        self.reads.append({"method": "GET", "route": route, "params": params, "bytes": len(raw)})
        if route == "/api/":
            return {"version": returned.get("x-zotero-version"), "api_version": returned.get("zotero-api-version")}, returned
        return json.loads(raw), returned

    def pages(self, route, params=None, cap=2000, page_size=100):
        if type(cap) is not int or not 1 <= cap <= 2000 or type(page_size) is not int or not 1 <= page_size <= 100:
            raise ValueError("PAGINATION_CAP_REQUIRED")
        rows = []
        while len(rows) < cap:
            limit = min(page_size, cap - len(rows))
            page, headers = self.get(route, {**(params or {}), "start": len(rows), "limit": limit})
            if not isinstance(page, list) or len(page) > limit:
                raise ValueError("INVALID_PAGE")
            rows.extend(page)
            total = headers.get("total-results")
            if total is not None:
                if not str(total).isdigit() or int(total) < len(rows):
                    raise ValueError("INVALID_RESULT_COUNT")
                if len(rows) == int(total):
                    return rows, True
            if len(page) < limit:
                return rows, total is None or len(rows) == int(total)
        return rows, False
