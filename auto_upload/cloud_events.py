"""Supabase Broadcast sends invalidations only. RPC revisions are authoritative."""
import json
import threading
import time
from urllib.parse import urlencode

_active = None


def publish(url, project):
    listener = _active
    if listener and listener.identity == (url, project):
        listener.pending.set()


class Listener:
    def __init__(self, url, key, project):
        self.identity = url, project
        self.key=key
        self.address = "wss://" + url.split("://")[1] + "/realtime/v1/websocket?" + urlencode(
            {"apikey": key, "vsn": "1.0.0"})
        self.topic = "realtime:catalogue-" + project
        self.stop = threading.Event()
        self.pending = threading.Event()
        self.changed = threading.Event()
        self.online = threading.Event()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="CloudEvents").start()

    def run(self):
        delay = 2
        while not self.stop.is_set():
            try:
                from websockets.sync.client import connect
                with connect(self.address, open_timeout=8, close_timeout=1, max_size=65536) as ws:
                    self.listen(ws)
            except Exception:
                pass  # Never log the connection URL. Timed reconciliation stays enabled.
            self.online.clear()
            self.stop.wait(delay)
            delay = min(delay * 2, 45)

    def listen(self, ws):
        def send(topic, event, payload, ref):
            ws.send(json.dumps(dict(topic=topic,event=event,payload=payload,ref=ref)))
        config = {"broadcast":{"self":False,"ack":False},"presence":{"enabled":False},"postgres_changes":[]}
        send(self.topic,"phx_join",{"config":config},"1")
        heartbeat = last = time.monotonic()
        while not self.stop.is_set():
            now = time.monotonic()
            if now-last > (45 if self.online.is_set() else 10):
                return
            if now-heartbeat > 20:
                send("phoenix","heartbeat",{},"2")
                heartbeat = now
            if self.online.is_set() and self.pending.is_set():
                self.pending.clear()
                send(self.topic,"broadcast",{"type":"broadcast","event":"refresh","payload":{}},"3")
            try:
                msg = json.loads(ws.recv(timeout=.2))
            except TimeoutError:
                continue
            event = msg.get("event")
            if event in ("phx_error","phx_close"):
                return
            if event == "phx_reply":
                if msg["payload"]["status"] != "ok":
                    return
                last = now
                if msg.get("ref") == "1":
                    self.online.set()
                    self.changed.set()
            elif (msg.get("topic")==self.topic and event=="broadcast"
                  and msg["payload"].get("event")=="refresh"):
                self.changed.set()


def watch(url="", key="", project=""):
    global _active
    if _active and (_active.identity != (url, project) or _active.key!=key or not url):
        _active.stop.set()
        _active = None
    if url and not _active:
        _active = Listener(url,key,project)
        _active.start()
    return _active
