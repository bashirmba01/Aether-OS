import queue
import unittest
from core.event_bus import EventBus


class TestEventBus(unittest.TestCase):
    def test_bounded_latest_events_and_cleanup(self):
        bus = EventBus(queue_size=2)
        channel = bus.subscribe()
        for i in range(4):
            bus.publish("task_progress", value=i)
        self.assertEqual(channel.get_nowait()["value"], 2)
        event = channel.get_nowait()
        self.assertEqual(event["value"], 3)
        self.assertTrue(event["resync"])
        bus.unsubscribe(channel)
        bus.publish("heartbeat")
        self.assertEqual(bus.subscriber_count, 0)
        with self.assertRaises(queue.Empty):
            channel.get_nowait()

    def test_payload_is_snapshotted(self):
        bus = EventBus()
        channel = bus.subscribe()
        card = {"fields": [{"value": "draft"}]}
        bus.publish("card_created", card=card)
        card["fields"][0]["value"] = "changed"
        self.assertEqual(channel.get_nowait()["card"]["fields"][0]["value"], "draft")

    def test_subscriber_limit(self):
        bus = EventBus(max_subscribers=1)
        channel = bus.subscribe()
        with self.assertRaises(RuntimeError):
            bus.subscribe()
        bus.unsubscribe(channel)
        bus.subscribe()

    def test_producers_emit_cards_tasks_emotion_and_calls(self):
        from core.event_bus import BUS
        from core.action_cards import ActionCardStore
        from core.policy import PilotTaskManager
        from core.emotion import EmotionState
        from core.twilio_calling import CallLog
        import tempfile
        from pathlib import Path
        channel = BUS.subscribe()
        try:
            store = ActionCardStore()
            card = store.push_card({"kind": "code_result", "code": "sample"})
            store.update_card(card["id"], status="done")
            store.set_brain_state("thinking")
            manager = PilotTaskManager()
            task = manager.create_task("test")
            manager.update_activity(task.id, "Checking")
            manager.finish_task(task.id, status="completed", report="Done", verified=True)
            EmotionState({}).set_emotion("happy")
            with tempfile.TemporaryDirectory() as tmp:
                CallLog(Path(tmp) / "calls.jsonl").record(direction="outbound", status="completed")
            events = []
            while not channel.empty():
                events.append(channel.get_nowait())
            self.assertTrue({"card_created", "card_updated", "brain_state", "task_progress", "emotion", "twilio_call_status"}.issubset({e["type"] for e in events}))
        finally:
            BUS.unsubscribe(channel)

    def test_real_http_sse_snapshot_and_incremental_event(self):
        import agent_server
        import http.client
        import json
        import threading
        import time
        import socket
        from http.server import ThreadingHTTPServer
        from unittest.mock import patch
        bus = EventBus()
        server = ThreadingHTTPServer(("127.0.0.1", 0), agent_server.AgentRequestHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        with patch.object(agent_server, "BUS", bus), patch.object(agent_server, "_emotion_state", return_value=None):
            thread.start()
            try:
                client.request("GET", "/events")
                connection_socket = client.sock
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("text/event-stream", response.getheader("Content-Type"))

                def read_event():
                    while True:
                        line = response.readline().decode("utf-8")
                        if line.startswith("data: "):
                            return json.loads(line[6:])
                        if not line:
                            self.fail("SSE ended unexpectedly")

                self.assertEqual(read_event()["version"], "v11")
                self.assertEqual(read_event()["type"], "snapshot")
                bus.publish("emotion", emotion="happy")
                self.assertEqual(read_event()["emotion"], "happy")
                connection_socket.shutdown(socket.SHUT_RDWR)
                response.close()
                deadline = time.monotonic() + 3
                while bus.subscriber_count and time.monotonic() < deadline:
                    bus.publish("heartbeat")
                    time.sleep(0.05)
                self.assertEqual(bus.subscriber_count, 0, "SSE subscriber leaked after disconnect")
            finally:
                client.close()
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
