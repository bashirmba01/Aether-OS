# MBA JINN — (c) 2026 Bashir — MIT License.
"""Capability tests, AREA A: general tasks, real-time data, browser, memory.

Real local execution (file ops, code run/fix loop, CSV analysis, document
generation, cross-process memory, headless browser form fill when Playwright
is installed). Network sources are mocked so the suite stays deterministic;
live behaviour was verified separately against the real APIs.

Run: python -m pytest tests/test_cap_general.py -q
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# 1. General tasks
# ---------------------------------------------------------------------------
class TestGeneralCodeAndFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        from skills import code_pilot
        self.cp = code_pilot.register()["run"]

    def test_write_run_fix_loop(self):
        script = os.path.join(self.tmp, "calc.py")
        out = self.cp({"action": "write_file", "path": script,
                       "content": "print('total', 1250 * 4 + 500)\nraise SystemExit(3)\n"})
        self.assertIn("Success", out)
        # Broken script: test_and_debug must report failure honestly.
        cmd = f'"{sys.executable}" "{script}"'
        # confirmed=True = user approved the shell command (policy gate).
        out = self.cp({"action": "test_and_debug", "cmd": cmd, "cwd": self.tmp,
                       "confirmed": True})
        self.assertIn("DIAGNOSIS NEEDED", out)
        self.assertIn("total 5500", out)
        # Fix it via edit_file, rerun: must pass with real output.
        out = self.cp({"action": "edit_file", "path": script,
                       "target": "raise SystemExit(3)", "replacement": "print('ok')"})
        self.assertIn("Success", out)
        self.assertTrue(os.path.isfile(script + ".bak"))
        out = self.cp({"action": "test_and_debug", "cmd": cmd, "cwd": self.tmp,
                       "confirmed": True})
        self.assertIn("ALL TESTS / SCRIPTS PASSED", out)
        self.assertIn("total 5500", out)

    def test_run_cmd_cross_platform_and_bad_timeout(self):
        out = self.cp({"action": "run_cmd",
                       "cmd": f'"{sys.executable}" -c "print(6*7)"',
                       "timeout": "not-a-number", "confirmed": True})
        self.assertIn("Exit Code: 0", out)
        self.assertIn("42", out)

    def test_process_status_self(self):
        out = self.cp({"action": "process_status", "name": "python"})
        self.assertNotIn("Error checking process", out)

    def test_file_organizer_and_collision_rename(self):
        from skills import file_organizer
        run = file_organizer.register()["run"]
        for name in ("a.jpg", "b.pdf", "c.mp3", "d.zip"):
            with open(os.path.join(self.tmp, name), "w") as fh:
                fh.write(name)
        out = run({"folder": self.tmp, "simulate": "true"})
        self.assertIn("Simulate", out)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "a.jpg")))
        out = run({"folder": self.tmp, "simulate": "false"})
        self.assertIn("Total Organized: 4", out)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "Images", "a.jpg")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "Documents", "b.pdf")))
        # Collision: a new loose a.jpg must be renamed, not silently skipped
        # while claiming "already organized", and must not overwrite.
        with open(os.path.join(self.tmp, "a.jpg"), "w") as fh:
            fh.write("newer")
        out = run({"folder": self.tmp, "simulate": "false"})
        self.assertIn("Total Organized: 1", out)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "Images", "a (1).jpg")))
        with open(os.path.join(self.tmp, "Images", "a.jpg")) as fh:
            self.assertEqual(fh.read(), "a.jpg")

    def test_csv_analysis_report(self):
        from skills import scientific_research
        csv_path = os.path.join(self.tmp, "sales.csv")
        with open(csv_path, "w") as fh:
            fh.write("product,qty,price\nrice,10,250\nrice,5,260\natta,20,180\nsugar,,300\n")
        out = scientific_research.register()["run"](
            {"action": "inspect_dataset", "file_path": csv_path})
        self.assertIn("4 rows x 3 cols", out)
        self.assertIn("qty: numeric n=3, missing=1, mean=11.667", out)
        self.assertIn("price: numeric n=4, missing=0, mean=247.500", out)

    def test_document_and_summary_generation(self):
        # Research brief with citations + dedup (document/summary generation).
        from skills import web_research
        out = web_research.register()["run"]({
            "action": "brief", "topic": "rice prices",
            "sources": [
                {"title": "Dawn", "url": "https://www.dawn.com/a",
                 "text": "Rice prices rose in Quetta markets this week. "
                         "Traders blame transport costs for the increase."},
                {"title": "Dawn copy", "url": "https://dawn.com/a/",
                 "text": "Rice prices rose in Quetta markets this week."},
            ]})
        self.assertIn("Sources: 1 used, 1 dropped", out)
        self.assertIn("[1] Dawn — https://www.dawn.com/a", out)
        # Analytics summary from supplied numbers.
        from skills import analytics
        out = analytics.register()["run"]({
            "action": "summary",
            "metrics": '{"sales": 5500, "orders": 40}',
            "previous_metrics": '{"sales": 5000, "orders": 40}'})
        self.assertIn("sales: 5500 (+10.0% vs previous 5000)", out)
        self.assertIn("Biggest mover: sales", out)

    def test_notes_export_contains_real_text(self):
        from core.memory import Memory
        from skills import notes_exporter
        mem = Memory(os.path.join(self.tmp, "mem.db"))
        mem.add_note("cap note alpha text")
        task_id = mem.add_task("cap task beta")
        mem.complete_task(task_id)
        out = notes_exporter.register()["run"](
            {"format": "markdown", "output_dir": self.tmp, "memory": mem})
        self.assertIn("Memory Export Completed", out)
        exported = [f for f in os.listdir(self.tmp) if f.endswith(".md")]
        self.assertEqual(len(exported), 1)
        with open(os.path.join(self.tmp, exported[0]), encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("cap note alpha text", body)
        self.assertIn("- [x] cap task beta", body)


# ---------------------------------------------------------------------------
# 2. Real-time data (mocked transport, real parsing/formatting)
# ---------------------------------------------------------------------------
class _FakeResp:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json


class TestRealtime(unittest.TestCase):
    def test_weather_has_source_and_observation_time(self):
        from core import free_apis

        def fake_get(url, params=None, headers=None, timeout=15):
            if "geocoding-api" in url:
                return _FakeResp(json_data={"results": [
                    {"name": "Quetta", "latitude": 30.18, "longitude": 66.99}]})
            return _FakeResp(json_data={
                "timezone": "Asia/Karachi",
                "current": {"time": "2026-12-26T20:00", "temperature_2m": -2.5,
                            "weather_code": 3, "wind_speed_10m": 5.6},
                "daily": {"temperature_2m_max": [2.2],
                          "temperature_2m_min": [-4.2]}})

        with mock.patch("core.free_apis.requests.get", side_effect=fake_get):
            out = free_apis.weather("Quetta")
        self.assertIn("-2.5°C", out)
        self.assertIn("Open-Meteo", out)
        self.assertIn("2026-12-26 20:00", out)
        self.assertIn("Asia/Karachi", out)

    def test_currency_pkr_fallback_with_rate_date(self):
        """Frankfurter has no PKR (404 live); er-api fallback must serve it."""
        from core import free_apis

        def fake_get(url, params=None, headers=None, timeout=15):
            if "frankfurter" in url:
                return _FakeResp(status_code=404, text='{"message":"not found"}')
            if "open.er-api.com" in url:
                return _FakeResp(json_data={
                    "result": "success",
                    "time_last_update_utc": "Sat, 26 Dec 2026 00:02:31 +0000",
                    "rates": {"PKR": 276.446054}})
            raise AssertionError(url)

        with mock.patch("core.free_apis.requests.get", side_effect=fake_get):
            out = free_apis.convert_currency(100, "USD", "PKR")
        self.assertIn("100.00 USD = 27,644.61 PKR", out)
        self.assertIn("26 Dec 2026", out)  # freshness stamp, not stale-as-live

    def test_currency_frankfurter_success_and_bad_inputs(self):
        from core import free_apis

        def fake_get(url, params=None, headers=None, timeout=15):
            return _FakeResp(json_data={"date": "2026-12-24",
                                        "rates": {"EUR": 92.0}})

        with mock.patch("core.free_apis.requests.get", side_effect=fake_get):
            out = free_apis.convert_currency(100, "USD", "EUR")
        self.assertIn("92.00 EUR", out)
        self.assertIn("rate date: 2026-12-24", out)
        with self.assertRaises(RuntimeError):
            free_apis.convert_currency(-5, "USD")
        self.assertIn("same currency", free_apis.convert_currency(10, "PKR", "PKR"))

    def test_news_empty_is_honest_failure(self):
        from core import news_horizon
        with mock.patch.object(news_horizon, "fetch_horizon_signals",
                               return_value={"ok": False, "items": [],
                                             "errors": ["Dawn News: HTTP 503"],
                                             "domain_name": "Pakistan",
                                             "generated_at": "2026-12-26T20:00:00"}):
            out = news_horizon.dispatch("fetch_live_news", {"domain": "pakistan"})
        self.assertFalse(out["ok"])
        self.assertIn("No fresh news items", out["result"])
        self.assertIn("HTTP 503", out["result"])

    def test_news_format_has_dates_and_sources(self):
        from core import news_horizon
        payload = {"domain_name": "Pakistan", "generated_at": "2026-12-26T20:05:15",
                   "items": [{"source": "Dawn News", "title": "Headline one",
                              "published_at": "Sat, 26 Dec 2026 21:02:58 +0500",
                              "url": "https://www.dawn.com/news/1"}],
                   "errors": []}
        out = news_horizon._format_news_result(payload)
        self.assertIn("[Dawn News] Headline one [Sat, 26 Dec 2026", out)
        self.assertIn("https://www.dawn.com/news/1", out)
        # Atom entries must carry published/updated too.
        atom = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                "<title>Atom story</title>"
                '<link href="https://example.com/x"/>'
                "<published>2026-12-26T10:00:00Z</published>"
                "<summary>Sum</summary></entry></feed>")
        items = news_horizon.parse_rss_atom(atom, source_name="AtomSrc")
        self.assertEqual(items[0]["published_at"], "2026-12-26T10:00:00Z")

    def test_web_search_news_trigger_and_no_results(self):
        from core import actions
        self.assertFalse(actions._is_news_query("Python latest stable release"))
        self.assertTrue(actions._is_news_query("gold rate Pakistan today"))
        self.assertTrue(actions._is_news_query("aaj ki khabar"))
        with mock.patch.object(actions, "_resolve_search_key", return_value=""), \
                mock.patch.object(actions, "_gemini_search_grounding", return_value=[]), \
                mock.patch.object(actions, "_ddgs_search", return_value=[]), \
                mock.patch.object(actions, "_rss_search", return_value=[]), \
                mock.patch.object(actions, "_wiki_search", return_value=[]):
            out = actions.run_web_search({"query": "zzzqqq nothing"}, dry_run=False)
        self.assertFalse(out["ok"])
        self.assertIn("No results", out["result"])
        # General query: Bing web results rank above Google News headlines.
        def fake_rss(url, tag):
            return [f"[{tag}] result - https://example.com/{tag.lower()}"]

        with mock.patch.object(actions, "_resolve_search_key", return_value=""), \
                mock.patch.object(actions, "_gemini_search_grounding", return_value=[]), \
                mock.patch.object(actions, "_ddgs_search", return_value=[]), \
                mock.patch.object(actions, "_rss_search", side_effect=fake_rss), \
                mock.patch.object(actions, "_wiki_search", return_value=[]):
            out = actions.run_web_search(
                {"query": "Python latest stable release"}, dry_run=False)
        self.assertTrue(out["ok"])
        self.assertTrue(out["result"].startswith("[Bing]"), out["result"])

    def test_date_time_include_timezone(self):
        from core import actions
        t = actions.dispatch("get_time")["result"]
        d = actions.dispatch("get_date")["result"]
        self.assertRegex(t, r"UTC[+-]\d{4}")
        self.assertRegex(d, r"\(\w+\)\.$")

    def test_research_fake_ip_proxy_and_ssrf(self):
        """Fake-IP DNS (198.18/15) + proxy -> proxy fetch; literals blocked."""
        import socket as _socket
        from core import research
        fake_dns = [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "",
                     ("198.18.232.45", 443))]
        env = {"https_proxy": "http://proxy.invalid:3128",
               "http_proxy": "http://proxy.invalid:3128", "NO_PROXY": ""}
        with mock.patch.dict(os.environ, env), \
                mock.patch("socket.getaddrinfo", return_value=fake_dns):
            self.assertEqual(research._should_use_proxy("https://example.com"),
                             "http://proxy.invalid:3128")
            self.assertEqual(research._should_use_proxy("http://127.0.0.1/x"), "")
            with mock.patch.object(
                    research, "_fetch_via_proxy",
                    return_value={"ok": True, "result": "via proxy"}) as fp:
                out = research.fetch_page("https://example.com")
            self.assertTrue(out["ok"])
            fp.assert_called_once()
        # Literal private targets stay blocked even with a proxy configured.
        with mock.patch.dict(os.environ, env):
            self.assertFalse(research.fetch_page("http://169.254.169.254/")["ok"])
            self.assertFalse(research.fetch_page("http://127.0.0.1/x")["ok"])


# ---------------------------------------------------------------------------
# 3. Browser
# ---------------------------------------------------------------------------
class TestBrowser(unittest.TestCase):
    def test_browser_use_gates_and_graceful_missing_package(self):
        from core.browser_use_client import BrowserUseClient
        client = BrowserUseClient(allowed_domains=["example.com"])
        out = client.run_task("open example", url="https://example.com")
        self.assertEqual(out.get("status"), "approval_required")
        out = client.run_task("x", url="https://evil.example.net", confirmed=True)
        self.assertFalse(out["ok"])
        self.assertIn("allowlist", out["error"])
        try:
            import browser_use  # noqa: F401
            self.skipTest("browser-use installed; missing-package path N/A")
        except ImportError:
            out = client.run_task("open example", url="https://example.com",
                                  confirmed=True)
            self.assertFalse(out["ok"])
            self.assertIn("browser-use is not installed", out["error"])
            self.assertIn("pip install browser-use", out["error"])

    def test_browser_use_injected_runner(self):
        from core.browser_use_client import BrowserUseClient
        client = BrowserUseClient(
            allowed_domains=["example.com"],
            runner=lambda task, url: {"ok": True, "result": "page title Example"})
        out = client.run_task("read title", url="https://example.com",
                              confirmed=True)
        self.assertTrue(out["ok"])
        self.assertIn("Example", out["result"])

    def test_browser_mcp_paths_and_scheme_guard(self):
        from mcp_servers import browser_mcp as bm
        # No literal-backslash relative paths on POSIX.
        self.assertTrue(bm.PROFILE_DIR.is_absolute(), bm.PROFILE_DIR)
        self.assertNotIn("\\", str(bm.PROFILE_DIR))
        out = bm._web_open({"url": "file:///etc/passwd"})
        self.assertIn("sirf http/https", out)

    def test_browser_pilot_screenshot_action(self):
        from skills import browser_pilot
        with mock.patch.object(browser_pilot, "_mcp_browser",
                               return_value="saved") as call:
            out = browser_pilot.register()["run"](
                {"action": "screenshot", "filename": "cap.png"})
        self.assertEqual(out, "saved")
        call.assert_called_once_with(
            "web_screenshot", {"filename": "cap.png", "full_page": False})

    def test_headless_open_extract_form_screenshot(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            self.skipTest("playwright not installed in this environment")
        import http.server
        import threading
        from pathlib import Path
        from mcp_servers import browser_mcp as bm

        page = (b"<html><head><title>Cap Test Page</title></head><body>"
                b"<h1>Salam Browser</h1>"
                b"<form onsubmit=\"document.getElementById('out').textContent="
                b"'Submitted: '+document.getElementById('name').value;"
                b"return false;\">"
                b"<label>Name <input id='name' placeholder='Your name'></label>"
                b"<button type='submit'>Submit Form</button></form>"
                b"<p id='out'></p></body></html>")

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(page)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.mkdtemp()
        old = (bm.PROFILE_DIR, bm._SCREEN_PATH, bm._META_PATH)
        old_env = os.environ.get("STONIC_BROWSER_HEADLESS")
        shot_dir = os.path.join(tmp, "shots")
        try:
            os.environ["STONIC_BROWSER_HEADLESS"] = "1"
            os.environ["MBA_SCREENSHOT_DIR"] = shot_dir
            bm.PROFILE_DIR = Path(tmp) / "profile"
            bm._SCREEN_PATH = bm.PROFILE_DIR / "live_screen.jpg"
            bm._META_PATH = bm.PROFILE_DIR / "live_meta.json"
            out = bm._web_open({"url": f"http://127.0.0.1:{port}/"})
            self.assertIn("Cap Test Page", out)
            self.assertIn("Salam Browser", out)
            bm._web_type({"target": "#name", "text": "Bashir Cap Test"})
            out = bm._web_click({"target": "Submit Form"})
            self.assertIn("Submitted: Bashir Cap Test", out)
            out = bm._web_extract_structured({})
            self.assertIn("Salam Browser", out)
            out = bm._web_screenshot({"filename": "cap_test.png"})
            self.assertIn("cap_test.png", out)
            shot = os.path.join(shot_dir, "cap_test.png")
            self.assertTrue(os.path.isfile(shot))
            with open(shot, "rb") as fh:
                self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
        finally:
            bm._close_browser()
            bm.PROFILE_DIR, bm._SCREEN_PATH, bm._META_PATH = old
            if old_env is None:
                os.environ.pop("STONIC_BROWSER_HEADLESS", None)
            else:
                os.environ["STONIC_BROWSER_HEADLESS"] = old_env
            os.environ.pop("MBA_SCREENSHOT_DIR", None)
            server.shutdown()


# ---------------------------------------------------------------------------
# 4. Memory / context / skill selection
# ---------------------------------------------------------------------------
class TestMemoryAndSkills(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_remember_recall_across_processes(self):
        db = os.path.join(self.tmp, "mem.db")
        write = (f"import sys; sys.path.insert(0, {ROOT!r}); "
                 f"from core.memory import Memory; m = Memory({db!r}); "
                 "m.remember('cap_fact', 'Humraz Rice Quetta'); print('wrote')")
        read = (f"import sys; sys.path.insert(0, {ROOT!r}); "
                f"from core.memory import Memory; m = Memory({db!r}); "
                "print(m.recall('cap_fact'))")
        r1 = subprocess.run([sys.executable, "-c", write],
                            capture_output=True, text=True, timeout=60)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = subprocess.run([sys.executable, "-c", read],
                            capture_output=True, text=True, timeout=60)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("Humraz Rice Quetta", r2.stdout)

    def test_long_conversation_and_search(self):
        from core.memory import Memory
        mem = Memory(os.path.join(self.tmp, "long.db"))
        for i in range(60):
            mem.record_turn("user", f"turn {i} about rice sales")
        recent = mem.recent(5)
        self.assertEqual([r["text"] for r in recent],
                         [f"turn {i} about rice sales" for i in range(55, 60)])
        self.assertLessEqual(len(mem.working_memory()), 10)
        hits = mem.search("rice sales")
        self.assertTrue(hits)

    def test_actions_remember_numeric_value(self):
        from core import actions
        from core.memory import Memory
        mem = Memory(os.path.join(self.tmp, "act.db"))
        out = actions.dispatch("remember", {"key": "rate", "value": 276},
                               memory=mem)
        self.assertTrue(out["ok"], out)
        out = actions.dispatch("recall", {"key": "rate"}, memory=mem)
        self.assertIn("276", out["result"])

    def test_skill_registry_sane(self):
        from core.skills import build_skill_index, load_skills
        skills = load_skills(os.path.join(ROOT, "skills"))
        self.assertGreaterEqual(len(skills), 89)
        index = build_skill_index(os.path.join(ROOT, "skills"))
        self.assertEqual(len(index), len(skills))
        self.assertTrue(all(e["parse_ok"] for e in index))
        self.assertTrue(all(e["description"] for e in index))
        self.assertEqual({e["name"] for e in index}, set(skills))

    def test_skill_selection_across_categories(self):
        from core.skill_router import SKILL_SPECS, route_by_meaning
        from core.skills import load_skills
        skills = load_skills(os.path.join(ROOT, "skills"))
        for _slug, py_name, _kws, _ext in SKILL_SPECS:
            self.assertIn(py_name, skills)
        ctx = {"skills": skills}
        cases = {
            "Quetta ka mausam batao": "weather",
            "weather in Lahore": "weather",
            "namaz ke auqat Quetta": "prayer_times",
            "100 dollar kitne rupees": "convert_currency",
            "calculate 1250*4": "calculate",
            "downloads folder organize karo": "file_organizer",
            "git status dikhao": "git_pilot",
            "pdf ka text nikalo": "pdf_toolkit",
            "qr code banao https://example.com": "qr_generator",
            "strong password generate karo": "password_vault",
            "aaj ki total sales batao": "business_query",
            "browser pilot navigate to https://example.com": "browser_pilot",
            "seo audit karo example.com": "seo_analyzer",
            "system doctor pc health": "system_doctor",
            "duplicate files dhoondo": "duplicate_finder",
            "translate hello to urdu": "text_translator",
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                picked = route_by_meaning(query, ctx)
                self.assertIsNotNone(picked, query)
                self.assertEqual(picked["skill"], expected, query)
        # Arg extraction regressions: city + currency code.
        picked = route_by_meaning("Lahore ka mausam batao", ctx)
        self.assertEqual(picked["args"]["city"], "Lahore")
        picked = route_by_meaning("100 dollar kitne rupees", ctx)
        self.assertEqual(picked["args"]["from_cur"], "USD")
        self.assertEqual(picked["args"]["amount"], 100.0)
        picked = route_by_meaning("namaz ke auqat Quetta", ctx)
        self.assertEqual(picked["args"]["city"], "Quetta")


if __name__ == "__main__":
    unittest.main()
