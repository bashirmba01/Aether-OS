"""Bounded in-process presentation events; no callbacks under producer locks."""
from __future__ import annotations

import copy
import queue
import threading
import time


class EventBus:
    def __init__(self, queue_size=128, max_subscribers=32):
        self._lock = threading.Lock()
        self._subscribers = set()
        self._sequence = 0
        self.queue_size = queue_size
        self.max_subscribers = max_subscribers

    @property
    def subscriber_count(self):
        with self._lock:
            return len(self._subscribers)

    def subscribe(self):
        with self._lock:
            if len(self._subscribers) >= self.max_subscribers:
                raise RuntimeError("Too many event subscribers")
            channel = queue.Queue(maxsize=self.queue_size)
            self._subscribers.add(channel)
            return channel

    def unsubscribe(self, channel):
        with self._lock:
            self._subscribers.discard(channel)

    def publish(self, event_type, **payload):
        with self._lock:
            self._sequence += 1
            event = copy.deepcopy({**payload, "type": event_type, "eventId": self._sequence, "ts": time.time()})
            for channel in self._subscribers:
                queued_event = event
                if channel.full():
                    try:
                        channel.get_nowait()
                    except queue.Empty:
                        pass
                    queued_event = {**event, "resync": True}
                channel.put_nowait(queued_event)
            return event


BUS = EventBus()


def publish(event_type, **payload):
    return BUS.publish(event_type, **payload)
