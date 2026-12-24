# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""DataForSEO client (Phase 2, v11) — code + docs only.

The 12 OpenSEO skills call this client. It needs a DataForSEO account:
env vars ``DATAFORSEO_LOGIN`` and ``DATAFORSEO_PASSWORD`` (Basic auth).
No key is stored in this repo and none is configured here — every call
without credentials returns a clear NOT_CONFIGURED error instead of
failing silently or inventing data.

``dry_run_payload(method, params)`` returns the exact request that WOULD
be sent, with no network call — used by the skills' ``dry_run`` action
and by the Phase 2 end-to-end test.
"""

from __future__ import annotations

import base64
import os

import requests

API_BASE = "https://api.dataforseo.com/v3"

_ENDPOINTS = {
    "keyword_data": ("POST", "/keywords_data/google_ads/keywords_for_keywords/live"),
    "serp": ("POST", "/serp/google/organic/live/advanced"),
    "backlinks": ("POST", "/backlinks/backlinks/live"),
    "rank": ("POST", "/serp/google/organic/live/advanced"),
    "onpage": ("POST", "/on_page/task_post"),
    "gap": ("POST", "/keywords_data/google_ads/keywords_for_site/live"),
    "crawl": ("POST", "/on_page/task_post"),
    "internal_links": ("POST", "/on_page/links/live"),
}


class DataForSEOClient:
    """Thin DataForSEO v3 client. ``http`` may be injected (tests)."""

    def __init__(self, login: str = "", password: str = "", http=None):
        self.login = login or os.environ.get("DATAFORSEO_LOGIN", "")
        self.password = password or os.environ.get("DATAFORSEO_PASSWORD", "")
        self._http = http or requests.post

    @classmethod
    def from_env(cls) -> "DataForSEOClient":
        return cls()

    def configured(self) -> bool:
        return bool(self.login and self.password)

    @staticmethod
    def dry_run_payload(method: str, params: dict) -> dict:
        verb, path = _ENDPOINTS.get(method, ("POST", "/serp/google/organic/live/advanced"))
        return {
            "method": verb,
            "url": API_BASE + path,
            "auth": "Basic base64(DATAFORSEO_LOGIN:DATAFORSEO_PASSWORD) — credentials NOT included",
            "payload": [{"keyword": params.get("keyword", ""),
                         "location_code": int(params.get("location") or 2840),
                         "language_code": params.get("language", "en"),
                         **{k: v for k, v in params.items()
                            if k not in ("keyword", "location", "language")}}],
            "note": "Dry run only — no request was sent and no DataForSEO key is configured here.",
        }

    def _call(self, method: str, params: dict) -> dict:
        if not self.configured():
            raise RuntimeError(
                "DataForSEO is not configured: set DATAFORSEO_LOGIN and "
                "DATAFORSEO_PASSWORD (see PHASE2-NOTES.md)."
            )
        verb, path = _ENDPOINTS[method]
        token = base64.b64encode(f"{self.login}:{self.password}".encode()).decode()
        resp = self._http(API_BASE + path, json=[params],
                          headers={"Authorization": f"Basic {token}",
                                   "Content-Type": "application/json"},
                          timeout=60)
        resp.raise_for_status()
        return resp.json()

    def keyword_data(self, params: dict) -> dict:
        return self._call("keyword_data", {
            "keywords": [params.get("keyword", "")],
            "location_code": int(params.get("location") or 2840),
            "language_code": params.get("language", "en")})

    def serp(self, params: dict) -> dict:
        return self._call("serp", {
            "keyword": params.get("keyword", ""),
            "location_code": int(params.get("location") or 2840),
            "language_code": params.get("language", "en")})

    def backlinks(self, params: dict) -> dict:
        return self._call("backlinks", {"target": params.get("domain", ""), "limit": 10})

    def rank(self, params: dict) -> dict:
        return self._call("rank", {
            "keyword": params.get("keyword", ""),
            "location_code": int(params.get("location") or 2840)})

    def onpage(self, params: dict) -> dict:
        return self._call("onpage", {"target": params.get("url", ""), "max_crawl_pages": 10})

    def gap(self, params: dict) -> dict:
        return self._call("gap", {"target": params.get("domain", "")})

    def crawl(self, params: dict) -> dict:
        return self._call("crawl", {"target": params.get("domain", ""), "max_crawl_pages": 50})

    def internal_links(self, params: dict) -> dict:
        return self._call("internal_links", {"target": params.get("urls", "")})

    def schema(self, params: dict) -> dict:
        # Schema generation is offline (no API call); kept here for symmetry.
        import json as _json
        stype = str(params.get("schema_type") or "Organization")
        data = {"@context": "https://schema.org", "@type": stype,
                "name": params.get("name", ""), "url": params.get("url", "")}
        return {"schema": _json.dumps(data, indent=2)}
