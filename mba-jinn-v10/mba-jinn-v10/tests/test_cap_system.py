"""Area B capability tests: Gmail/comms + PC work + running tasks + reliability.

Safety: NO real sends. Gmail/WhatsApp/Twilio run against fake transports or
the unconfigured path only. The only "recipient" used is the owner's own
address in fake-transport payloads.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OWNER = "bashirmba01@gmail.com"


@pytest.fixture(autouse=True)
def _no_real_creds(monkeypatch):
    for var in ("GMAIL_OAUTH_CLIENT_SECRETS", "GMAIL_OAUTH_TOKEN_FILE",
                "WHATSAPP_CLOUD_PHONE_NUMBER_ID", "WHATSAPP_CLOUD_TOKEN",
                "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER",
                "SMTP_USER", "SMTP_PASS", "MBA_JINN_TASK_REGISTRY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GMAIL_OAUTH_TOKEN_FILE", "/nonexistent-cap-test/token.json")


# ---------------------------------------------------------------------------
# 1. Gmail / comms (fake transport + unconfigured)
# ---------------------------------------------------------------------------

class _FakeReq:
    def __init__(self, payload):
        self._payload = payload

    def execute(self):
        return self._payload


class _FakeMessages:
    def __init__(self, store):
        self.store = store

    def list(self, userId, q, maxResults):
        self.store["list_q"] = q
        return _FakeReq({"messages": [{"id": "m1"}, {"id": "m2"}]})

    def get(self, userId, id, format):
        body = base64.urlsafe_b64encode(b"Assalam-o-Alaikum, kal meeting hai.").decode()
        return _FakeReq({
            "id": id, "snippet": "kal meeting", "labelIds": ["INBOX", "UNREAD"],
            "payload": {
                "mimeType": "multipart/alternative",
                "headers": [{"name": "From", "value": "ahmad@example.com"},
                            {"name": "Subject", "value": "Meeting"},
                            {"name": "Date", "value": "Sat, 27 Sep 2026 10:00:00 +0500"}],
                "parts": [{"mimeType": "text/plain", "body": {"data": body}}],
            },
        })

    def send(self, userId, body):
        self.store["sent_raw"] = body["raw"]
        return _FakeReq({"id": "sent-1"})

    def modify(self, userId, id, body):
        return _FakeReq({"labelIds": ["INBOX"] + body["addLabelIds"]})


class _FakeDrafts:
    def __init__(self, store):
        self.store = store

    def create(self, userId, body):
        self.store["draft_raw"] = body["message"]["raw"]
        return _FakeReq({"id": "draft-1"})


class _FakeGmailService:
    def __init__(self):
        self.store = {}

    def users(self):
        store = self.store

        class _Users:
            def messages(self_inner):
                return _FakeMessages(store)

            def drafts(self_inner):
                return _FakeDrafts(store)

        return _Users()


def test_gmail_unconfigured_clear_error_no_fake_success():
    from core import gmail_oauth, inbox
    assert gmail_oauth.oauth_configured({}) is False
    with pytest.raises(RuntimeError, match="not configured"):
        gmail_oauth.GmailOAuthClient({})
    out = inbox.summarize_inbox({}, backend="oauth")
    assert "tayyar nahi" in out and "not configured" in out


def test_gmail_fake_inbox_search_read_draft_send():
    from core import gmail_oauth
    svc = _FakeGmailService()
    client = gmail_oauth.GmailOAuthClient({}, service=svc)
    unread = client.unread_important(5)
    assert svc.store["list_q"] == "is:unread"
    assert [m["uid"] for m in unread] == ["m1", "m2"]
    assert unread[0]["subject"] == "Meeting"
    found = client.search_inbox("meeting", 5)
    assert svc.store["list_q"] == "meeting" and len(found) == 2
    full = client.read_message("m1")
    assert "kal meeting hai" in full["body"]
    draft = client.create_draft(OWNER, "Re: Meeting", "Theek hai")
    assert draft == {"ok": True, "id": "draft-1", "to": OWNER}
    assert "sent_raw" not in svc.store  # draft must NOT send
    sent = client.send(OWNER, "Test", "hello")
    assert sent["ok"] and sent["id"] == "sent-1"
    raw = base64.urlsafe_b64decode(svc.store["sent_raw"]).decode()
    assert OWNER in raw and "Subject: Test" in raw
    with pytest.raises(ValueError):
        client.send("not-an-email", "x", "y")
    with pytest.raises(ValueError):
        client.read_message("")


def test_inbox_send_gates_address_book_and_confirmation(tmp_path):
    from core import email_marketing as em
    from core import inbox
    cfg = {"email_marketing": {"db_path": str(tmp_path / "m.db"),
                               "from_email": OWNER}}
    # Unknown address: refused even when confirmed.
    out = inbox.send_email("stranger@example.com", "s", "b", cfg, confirmed=True)
    assert out.startswith("Inkar")
    assert "add ho gaya" in em.add_contact("Bashir", OWNER, config=cfg)
    # Known contact but unconfirmed (incl. string "false"): confirmation ask,
    # and the fake transport must see NO send.
    svc = _FakeGmailService()
    for confirmed in (False, "false", "no", None):
        out = inbox.send_email(OWNER, "s", "b", cfg, confirmed=confirmed,
                               backend="oauth", gmail_service=svc)
        assert "CONFIRMATION" in out, confirmed
    assert "sent_raw" not in svc.store
    # Confirmed via fake OAuth transport: sends to owner only.
    out = inbox.send_email(OWNER, "s", "b", cfg, confirmed=True,
                           backend="oauth", gmail_service=svc)
    assert out.startswith("✅") and "sent_raw" in svc.store
    # Confirmed but unconfigured OAuth: clear failure, no fake success.
    out = inbox.send_email(OWNER, "s", "b", cfg, confirmed=True, backend="oauth")
    assert not out.startswith("✅") and "not configured" in out


def test_inbox_guard_skill_unconfigured_and_draft(tmp_path, monkeypatch):
    from skills import inbox_guard
    monkeypatch.setattr("core.config.load_config", lambda: {})
    out = inbox_guard._run({"action": "unread"})
    assert "tayyar nahi" in out  # clear message, no crash
    out = inbox_guard._run({"action": "draft", "to": OWNER, "subject": "t", "body": "b"})
    assert "Draft nahi ban saka" in out and "not configured" in out
    assert "samajh nahi" in inbox_guard._run({"action": "bogus"})


def test_whatsapp_cloud_mock_and_unconfigured():
    from core import whatsapp_cloud as wc
    with pytest.raises(RuntimeError, match="not configured"):
        wc.WhatsAppCloudClient({}).send_text("03000000000", "hi")
    calls = []

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"messages": [{"id": "wamid.1"}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json))
        return _Resp()

    client = wc.WhatsAppCloudClient({}, http_post=fake_post,
                                    phone_number_id="123", token="test-token")
    res = client.send_text("0300-0000000", "salam")
    assert res["ok"] and res["to"] == "923000000000" and res["message_id"] == "wamid.1"
    assert calls[0][1]["text"]["body"] == "salam"
    with pytest.raises(ValueError):
        client.send_text("123", "hi")
    with pytest.raises(ValueError):
        client.send_text("03000000000", "  ")


def test_twilio_mock_and_unconfigured(tmp_path):
    from core import twilio_calling as tw
    with pytest.raises(RuntimeError, match="not configured"):
        tw.TwilioVoiceClient({}).place_call("+923000000000", "hi")
    created = {}

    class _Calls:
        def create(self, **kwargs):
            created.update(kwargs)
            return type("C", (), {"sid": "CA123"})()

    fake_client = type("FC", (), {"calls": _Calls()})()
    client = tw.TwilioVoiceClient(
        {}, client=fake_client, account_sid="ACx", auth_token="t",
        from_number="+10000000000",
        log=tw.CallLog(path=str(tmp_path / "calls.jsonl")))
    res = client.place_call("0300-0000000", "salam")
    assert res["ok"] and res["call_sid"] == "CA123"
    assert created["to"] == "+923000000000"
    with pytest.raises(ValueError):
        client.place_call("112", "hi")  # emergency refused


def test_hud_send_approval_actually_blocks():
    """Deny / no-HUD => sender never runs. Approve => runs exactly once."""
    from core import hud_actions, policy
    mgr = policy.PilotTaskManager()
    sent = []
    # No HUD polling: blocked before execute.
    res = hud_actions.request_gmail_send(
        to=OWNER, subject="t", body="b", manager=mgr, timeout_s=0.2,
        sender=lambda to, s, b: sent.append(to) or {"ok": True})
    assert not res["ok"] and sent == []

    mgr.note_hud_poll()

    def answer(approved):
        def _go():
            for _ in range(100):
                for t in mgr.list_public():
                    if t.get("approval"):
                        mgr.answer_approval(t["id"], t["approval"]["id"], approved)
                        return
                time.sleep(0.02)
        threading.Thread(target=_go, daemon=True).start()

    answer(False)
    res = hud_actions.request_gmail_send(
        to=OWNER, subject="t", body="b", manager=mgr, timeout_s=5,
        sender=lambda to, s, b: sent.append(to) or {"ok": True})
    assert not res["ok"] and sent == []  # denied: NOT sent

    mgr.note_hud_poll()
    answer(True)
    res = hud_actions.request_gmail_send(
        to=OWNER, subject="t", body="b", manager=mgr, timeout_s=5,
        sender=lambda to, s, b: sent.append(to) or {"ok": True})
    assert res["ok"] and sent == [OWNER]


# ---------------------------------------------------------------------------
# 2. PC work
# ---------------------------------------------------------------------------

def test_policy_screen_dangerous_tools():
    from core import policy
    ask = lambda name, args: policy.screen_action(name, args)["level"]  # noqa: E731
    assert ask("pc_process", {"op": "start", "command": "rm -rf /tmp/x"}) == "ask"
    assert ask("pc_process", {"op": "start", "command": "sudo rm x"}) == "never"
    assert ask("pc_process", {"op": "list"}) == "auto"
    assert ask("pc_process", {"op": "kill", "proc_id": "p1"}) == "ask"
    assert ask("desktop_action", {"action": "whatsapp_send", "message": "hi"}) == "ask"
    assert ask("desktop_action", {"action": "gmail_send", "body": "hi"}) == "ask"
    assert ask("desktop_action", {"action": "close_app", "app": "chrome"}) == "ask"
    assert ask("desktop_action", {"action": "gmail_send", "body": "hi",
                                  "confirmed": "false"}) == "ask"
    assert ask("desktop_action", {"action": "gmail_send", "body": "hi",
                                  "confirmed": True}) == "auto"
    assert ask("whatsapp_send", {"message": "hi"}) == "ask"
    assert ask("send_email", {"body": "hi", "confirmed": "false"}) == "ask"
    assert ask("inbox_guard", {"action": "send", "body": "hi"}) == "ask"
    assert ask("inbox_guard", {"action": "unread"}) == "auto"
    assert ask("pc_exec_session", {"command": "echo hi"}) == "auto"
    assert ask("fs_read", {"path": "~/.ssh/id_ed25519"}) == "never"
    assert policy.is_confirmed("false") is False
    assert policy.is_confirmed(True) is True
    assert policy.is_confirmed("haan") is True


def test_shell_session_linux_cwd_persists(tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX shell session")
    from core import desktop_skills as ds
    sid = f"cap-{os.getpid()}"
    res = ds.shell_exec_session("echo hello-cap", session_id=sid, timeout_seconds=10)
    assert res["ok"] and "hello-cap" in res["result"]
    res = ds.shell_exec_session(f"cd {tmp_path}", session_id=sid, timeout_seconds=10)
    assert res["ok"] and res["cwd"] == str(tmp_path)
    res = ds.shell_exec_session("pwd", session_id=sid, timeout_seconds=10)
    assert str(tmp_path) in res["result"]
    res = ds.shell_exec_session("exit 3", session_id=sid, timeout_seconds=10)
    assert not res["ok"]
    res = ds.shell_exec_session("sleep 5", session_id=sid, timeout_seconds=1)
    assert not res["ok"] and "timed out" in res["result"]
    assert not ds.shell_exec_session("", session_id=sid)["ok"]
    assert not ds.shell_exec_session("echo x", session_id=sid,
                                     timeout_seconds="bogus")["ok"] is False


def test_pc_info_clipboard_screenshot_linux_graceful():
    from core import actions, desktop_skills as ds
    tel = ds.get_system_telemetry()
    assert tel["ok"] and tel["cpu_cores"] >= 1
    if os.name != "nt":
        assert tel["ram_total_gb"] > 0 and tel["disks"]  # real values, no fake zeros
        assert ds.list_windows()["ok"] is False
        assert "Windows-only" in ds.list_windows()["result"]
        assert ds.inspect_screen_ui()["ok"] is False
        clip = ds.get_clipboard()
        # Either a real clipboard tool exists or a clear install message.
        assert clip["ok"] or "wl-clipboard" in clip["result"]
    shot = actions.dispatch("screenshot", {"path": "/tmp/cap-shot.png"})
    assert shot["ok"] or "Screenshot failed" in shot["result"]  # headless: honest fail
    assert actions.dispatch("nope", {})["ok"] is False
    assert actions.dispatch("get_time", "not-a-dict")["ok"] is True


def test_pc_skills_linux_no_crash():
    from skills import clipboard_manager, process_terminator, smart_reminder, system_doctor
    out = system_doctor._run({"action": "check_all"})
    assert "RAM" in out and "Disk" in out
    out = clipboard_manager._run({"action": "read"})
    assert "Clipboard" in out  # content, empty, or clear unavailable message
    assert "chal nahi raha" in process_terminator._run({"name": "cap-not-running-xyz"})
    assert "Security Block" in process_terminator._run({"name": "systemd"})
    assert "Security Block" in process_terminator._run({"name": "a/b"})
    assert "0 se zyada" in smart_reminder._run({"minutes": -5, "message": "x"})
    assert "number me" in smart_reminder._run({"minutes": "abc", "message": "x"})


def test_filesystem_ops_and_private_path_block(tmp_path):
    from mcp_servers import builtin_mcp as m
    target = tmp_path / "note.txt"
    assert "Successfully wrote" in m._fs_write({"path": str(target), "content": "salam\nline2"})
    assert "salam" in m._fs_read({"path": str(target)})
    assert "Updated" in m._fs_edit({"path": str(target), "target": "salam",
                                    "replacement": "hello"})
    assert "note.txt" in m._fs_list({"path": str(tmp_path)})
    assert "hello" in m._fs_search({"root_dir": str(tmp_path), "pattern": "hello"})
    assert "Directory ready" in m._fs_mkdir({"path": str(tmp_path / "sub")})
    # Invalid input: error strings, no exceptions, no fake success.
    assert m._fs_write({"path": "", "content": "x"}).startswith("Error")
    assert m._fs_read({"path": ""}).startswith("Error")
    assert m._fs_read({"path": str(target), "start_line": "bogus"})
    assert "Blocked" in m._fs_read({"path": "~/.ssh/id_ed25519"})
    assert "Blocked" in m._fs_write({"path": "~/.ssh/evil", "content": "x"})
    assert "Invalid regex" in m._fs_search({"root_dir": str(tmp_path), "pattern": "([bad"})


def test_mcp_pc_exec_approval_gate():
    from mcp_servers import builtin_mcp as m
    assert "hi-mcp" in m._pc_exec({"cmd": "echo hi-mcp"})
    out = m._pc_exec({"cmd": "rm -rf /tmp/cap-nonexistent"})
    assert "APPROVAL_REQUIRED" in out
    out = m._pc_exec({"cmd": "rm -rf /tmp/cap-nonexistent", "confirmed": "false"})
    assert "APPROVAL_REQUIRED" in out
    out = m._pc_exec({"cmd": "sudo ls", "confirmed": True})
    assert "COMMAND_BLOCKED" in out
    if os.name != "nt":
        assert "Windows-only" in m._pc_windows({})
        assert "python" in m._pc_processes({"name": "python"}).lower()


def test_code_pilot_linux_and_ask_gate(tmp_path):
    from skills import code_pilot as cp
    assert "hi-cp" in cp._run({"action": "run_cmd", "cmd": "echo hi-cp"})
    out = cp._run({"action": "run_cmd", "cmd": "rm -rf /tmp/cap-nonexistent"})
    assert out.startswith("APPROVAL_REQUIRED")
    f = tmp_path / "a.txt"
    assert "Success" in cp._run({"action": "write_file", "path": str(f), "content": "x"})
    assert "x" in cp._run({"action": "read_file", "path": str(f)})
    assert "bogus" not in cp._run({"action": "run_cmd", "cmd": "echo y", "timeout": "bogus"})


def test_site_vault_refuses_plaintext_on_linux():
    if os.name == "nt":
        pytest.skip("DPAPI path is Windows")
    from core import site_vault
    res = site_vault.save_credential("example.com", "u", "p")
    assert res["ok"] is False and "DPAPI" in res["error"]
    assert site_vault.save_secret_blob("x", {"a": 1})["ok"] is False


# ---------------------------------------------------------------------------
# 3. Running-task handling
# ---------------------------------------------------------------------------

def test_task_manager_parallel_cancel_progress():
    from core import policy
    mgr = policy.PilotTaskManager()
    tasks = [mgr.create_task(f"job {i}") for i in range(policy.MAX_CONCURRENT_TASKS)]
    with pytest.raises(RuntimeError, match="concurrent"):
        mgr.create_task("one too many")
    queued = mgr.create_task("queued job", queue_if_full=True)
    assert queued.status == "queued"
    assert mgr.claim_next_queued() is None  # still full
    mgr.update_activity(tasks[0].id, "Working", step={"label": "step1"})
    pub = {t["id"]: t for t in mgr.list_public()}
    assert pub[tasks[0].id]["activity"] == "Working"
    assert pub[tasks[0].id]["stepsCount"] == 1
    # Unknown id stops nothing (regression: used to stop ALL).
    assert mgr.stop_task("task_doesnotexist") == []
    assert mgr.get_task(tasks[1].id).status == "running"
    # Cancel wins over a late finish.
    assert mgr.stop_task(tasks[0].id) == [tasks[0].id]
    mgr.finish_task(tasks[0].id, status="completed", report="late", verified=True)
    assert mgr.get_task(tasks[0].id).status == "cancelled"
    claimed = mgr.claim_next_queued()
    assert claimed is not None and claimed.id == queued.id and claimed.status == "running"
    mgr.finish_task(claimed.id, status="completed", report="done", verified=True)
    assert mgr.get_task(claimed.id).status == "completed"


def test_task_manager_persistence_and_recovery(tmp_path):
    from core import policy
    path = str(tmp_path / "tasks.json")
    mgr = policy.PilotTaskManager(persist_path=path)
    running = mgr.create_task("long job")
    done = mgr.create_task("short job")
    mgr.finish_task(done.id, status="completed", report="ok", verified=True)
    assert Path(path).is_file()
    # Simulate restart: running -> interrupted, completed retained.
    mgr2 = policy.PilotTaskManager(persist_path=path)
    assert mgr2.get_task(running.id).status == "interrupted"
    assert mgr2.get_task(done.id).status == "completed"
    requeued = mgr2.requeue_task(running.id)
    assert requeued is not None and requeued.status == "queued"
    claimed = mgr2.claim_next_queued()
    assert claimed is not None and claimed.id == running.id


def test_approval_timeout_and_deny_block():
    from core import policy
    mgr = policy.PilotTaskManager()
    task = mgr.create_task("needs approval")
    # No HUD: immediate fail-closed.
    ok, code = mgr.request_approval(task.id, "pc_exec", "r", "d", timeout_s=0.2)
    assert (ok, code) == (False, "APPROVAL_REQUIRED_NO_HUD")
    mgr.note_hud_poll()
    ok, code = mgr.request_approval(task.id, "pc_exec", "r", "d", timeout_s=0.2)
    assert (ok, code) == (False, "APPROVAL_TIMEOUT")
    # Wrong approval id cannot approve.
    mgr.note_hud_poll()
    result = {}
    th = threading.Thread(target=lambda: result.update(
        zip(("ok", "code"), mgr.request_approval(task.id, "pc_exec", "r", "d", timeout_s=5))))
    th.start()
    for _ in range(100):
        pub = mgr.get_task(task.id)
        if pub.pending_approval:
            assert mgr.answer_approval(task.id, "ap_wrong", True) is False
            assert mgr.answer_approval(task.id, pub.pending_approval.id, True) is True
            break
        time.sleep(0.02)
    th.join(timeout=5)
    assert result == {"ok": True, "code": "APPROVED"}


def test_process_supervisor_lifecycle_and_kill_tree(tmp_path):
    from core.harness import ProcessSupervisor
    sup = ProcessSupervisor()
    assert sup.start("")["ok"] is False
    assert sup.start("echo x", cwd="/nonexistent-cap-dir")["ok"] is False
    res = sup.start("echo hello-proc")
    assert res["ok"]
    done = sup.wait(res["id"], timeout_s=10)
    assert done["running"] is False and done["returncode"] == 0
    assert "hello-proc" in done["output"]
    # Long task: poll shows running, kill actually stops the whole tree.
    marker = tmp_path / "child-alive.txt"
    child = tmp_path / "child.py"
    child.write_text(f"import time; time.sleep(2); open({str(marker)!r}, 'w').write('x')")
    parent = tmp_path / "parent.py"
    parent.write_text(
        f"import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, {str(child)!r}])\n"
        f"time.sleep(30)\n")
    res = sup.start(f"{sys.executable} {parent}")
    assert res["ok"]
    time.sleep(0.5)
    assert sup.poll(res["id"])["running"] is True
    killed = sup.kill(res["id"])
    assert killed["running"] is False
    time.sleep(2.5)
    assert not marker.exists(), "child process survived kill (tree not terminated)"
    assert sup.poll("proc_unknown")["ok"] is False
    assert sup.kill("proc_unknown")["ok"] is False
    # Parallel processes.
    ids = [sup.start("echo par")["id"] for _ in range(3)]
    for pid in ids:
        assert sup.wait(pid, timeout_s=10)["returncode"] == 0
    assert len(sup.list_processes()) >= 3


def test_scheduler_persistence_run_cancel(tmp_path):
    from core import scheduler as sch
    cfg = {"scheduler": {"db_path": str(tmp_path / "jobs.db")}}
    ran = []
    sch.register_task("cap.test_task", lambda c, a: ran.append(a) or "ran-ok")
    sch.register_task("cap.boom", lambda c, a: (_ for _ in ()).throw(RuntimeError("boom")))
    s = sch.Scheduler(cfg)
    assert "Job lag gaya" in s.schedule("cap job", "30s", "cap.test_task", {"n": 1})
    assert "Job lag gaya" in s.schedule("boom job", "30s", "cap.boom")
    assert "nahi mila" in s.schedule("x", "30s", "cap.missing")
    assert "Ghalat" in s.schedule("x", "bogus-spec", "cap.test_task")
    # Persistence across instances (restart).
    s2 = sch.Scheduler(cfg)
    assert "cap job" in s2.list_jobs()
    import datetime as dt
    results = s2.run_due(now=dt.datetime.now() + dt.timedelta(minutes=5))
    assert any("ran-ok" in r for r in results)
    assert any("boom" in r for r in results)  # failing job reported, others still ran
    assert ran == [{"n": 1}]
    assert "cancel ho gaya" in s2.cancel_job(1)
    assert "nahi mila" in s2.cancel_job(9999)


# ---------------------------------------------------------------------------
# 4. Reliability
# ---------------------------------------------------------------------------

def test_main_dispatch_ask_blocks_without_hud():
    """Regression: task + no HUD used to EXECUTE ask-level tools."""
    import main as mba_main
    ctx = {"config": {}, "skills": {}, "limited": False, "interactive": False,
           "memory": None, "llm": None}
    _, dispatch = mba_main._make_registry(ctx, task_id="task_captest")
    marker = Path("/tmp/cap-approval-marker.txt")
    marker.write_text("alive")
    try:
        res = dispatch("pc_exec_session", {"command": f"rm {marker}"})
        assert res["ok"] is False and "APPROVAL_REQUIRED" in res["result"]
        assert marker.exists(), "dangerous command executed without approval"
        res = dispatch("desktop_action", {"action": "whatsapp_send",
                                          "to": "x", "message": "hi"})
        assert res["ok"] is False and "APPROVAL_REQUIRED" in res["result"]
        res = dispatch("pc_process", {"op": "start", "command": f"rm {marker}"})
        assert res["ok"] is False and marker.exists()
        # Read-only shell still works.
        res = dispatch("pc_exec_session", {"command": "echo cap-ok"})
        assert res["ok"] and "cap-ok" in res["result"]
    finally:
        marker.unlink(missing_ok=True)


def test_connected_apps_unconfirmed_send_never_falls_back(monkeypatch):
    from core import connected_apps as ca
    # Disabled/failed Composio skill + unconfirmed send: fallback sender
    # must not run (previously confirmed defaulted True in the fallback).
    monkeypatch.setattr(ca, "execute_app_action",
                        lambda name, args, llm=None: {"ok": False, "error": "disabled"})
    called = []
    monkeypatch.setattr(ca, "_gmail_fallback_dispatch",
                        lambda name, args, res: called.append(name) or {"ok": True})
    res = ca.dispatch("send_email", {"recipient_email": OWNER, "subject": "t", "body": "b"})
    assert called == [] and res["ok"] is False
    res = ca.dispatch("send_email", {"recipient_email": OWNER, "subject": "t",
                                     "body": "b", "confirmed": "false"})
    assert called == []
    res = ca.dispatch("send_email", {"recipient_email": OWNER, "subject": "t",
                                     "body": "b", "confirmed": True})
    assert called == ["send_email"]


def test_llm_unavailable_and_tool_failure_recovery(tmp_path):
    from core import agent as agent_mod
    from core.llm import BaseLLM, make_llm

    class DeadLLM(BaseLLM):
        def is_available(self):
            return False

        def chat(self, messages):
            raise RuntimeError("down")

    res = agent_mod.run_goal("do thing", config={}, llm=DeadLLM("x"),
                             list_tools_fn=list, dispatch_fn=lambda n, a: {},
                             run_dir=str(tmp_path / "run1"))
    assert res["ok"] is False and "LLM" in res["result"]

    class FlakyLLM(BaseLLM):
        def __init__(self):
            super().__init__("mock")
            self.calls = 0

        def is_available(self):
            return True

        def chat(self, messages):
            return "1. boom_tool chalao"

        def chat_with_tools(self, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return {"content": "", "tool_calls": [
                    {"name": "boom_tool", "arguments": {}}]}
            return {"content": "", "tool_calls": [
                {"name": "finish", "arguments": {"summary": "recovered"}}]}

    def dispatch(name, args):
        if name == "boom_tool":
            return {"ok": False, "result": "tool exploded"}
        return {"ok": True, "result": "ok"}

    res = agent_mod.run_goal(
        "do thing", config={}, llm=FlakyLLM(),
        list_tools_fn=lambda: [{"name": "boom_tool", "description": "x", "args": {}}],
        dispatch_fn=dispatch, run_dir=str(tmp_path / "run2"), max_steps=5,
        interactive=False)
    assert "recovered" in res["result"]  # failure observed, loop continued

    with pytest.raises(ValueError, match="Unknown LLM provider"):
        make_llm({"llm": {"provider": "nope"}})
    with pytest.raises(ValueError, match="timeout"):
        make_llm({"llm": {"provider": "ollama", "timeout": "abc"}})
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(RuntimeError, match="needs an API key"):
            make_llm({"llm": {"provider": "groq"}})


def test_invalid_inputs_do_not_crash():
    from core import desktop_skills as ds, policy, scheduler as sch
    assert ds.dispatch("pc_process", {"op": "bogus"})["ok"] is False
    assert ds.dispatch("pc_process", {"op": "poll", "proc_id": "x", "tail": "bogus"})["ok"] is False
    assert ds.dispatch("unknown_tool", {})["ok"] is False
    assert ds.desktop_action({"action": "set_volume", "level": "bogus"})["ok"] is False
    assert policy.screen_action("", None)["level"] == "auto"
    assert policy.screen_action("pc_exec", {"command": None})["level"] in ("ask", "auto")
    with pytest.raises(ValueError):
        sch.parse_spec("")
    with pytest.raises(ValueError):
        sch.parse_spec("daily@25:99")
    assert sch.parse_spec("10m")[1] == 600
