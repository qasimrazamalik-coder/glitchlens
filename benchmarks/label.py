"""Local page to label detections by eye: python benchmarks/label.py [FOLDER WITH VIDEOS]

Opens http://127.0.0.1:8765. Keys: M mistake, S style, U cannot tell, Z undo. Answers go to
media/labels.jsonl, and nothing leaves this computer.
"""

from __future__ import annotations

import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from common import ROOT

FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "media" / "src"
OUT = ROOT / "media" / "labels.jsonl"
PAGE = """<!doctype html><html lang=en><meta charset=utf-8><title>Label: mistake or style</title>
<style>body{background:#15171a;color:#e8e8e6;font:16px system-ui;margin:0;display:grid;place-items:center;min-height:100vh}
img{max-width:96vw;display:block;margin:12px auto}main{text-align:center}button{font:inherit;padding:10px 18px;margin:4px}</style>
<main><p id=q>Loading</p><img id=i alt=""><p><button data-k=m>M mistake</button><button data-k=s>S style</button>
<button data-k=u>U cannot tell</button><button data-k=z>Z undo</button></p></main><script>
let c;async function next(){c=await (await fetch('/next')).json();
q.textContent=c.done?'All done':c.text+'  ('+c.left+' left)';i.src=c.done?'':'/pic?'+encodeURIComponent(c.key)}
async function send(k){if(c.done&&k!='z')return;await fetch('/label',{method:'POST',body:JSON.stringify({key:c.key,answer:k})});next()}
onkeydown=e=>{if('msuz'.includes(e.key.toLowerCase()))send(e.key.toLowerCase())}
document.querySelectorAll('button').forEach(b=>b.onclick=()=>send(b.dataset.k));next()</script></html>"""

queue: list[dict] = []
pictures: dict[str, bytes] = {}
ready = threading.Condition()
finished = False


def answers() -> list[dict]:
    return [json.loads(x) for x in OUT.read_text("utf8").splitlines()] if OUT.exists() else []


def worker() -> None:
    """Scan videos one after another; the page can start while this runs."""
    global finished
    from glitchlens import core, look, report

    known = {a["key"] for a in answers()}
    for p in sorted(FOLDER.glob("*.mp4")):
        try:
            s = core.scan(p)
        except Exception as e:  # one unreadable file must not end the session
            print(p.name, e)
            continue
        for n, c in enumerate(s.candidates, 1):
            key = f"{p.name}#{c.kind}#{c.start:.3f}"
            if key in known:
                continue
            im, _ = look.sheet([(n, c)], s.signals, 1500)
            with ready:
                pictures[key] = look.encode(im)
                queue.append({"key": key, "text": f"{p.name}: {c.kind} at {report.clock(c.start)}"})
                ready.notify_all()
    with ready:
        finished = True
        ready.notify_all()


class Page(BaseHTTPRequestHandler):
    def reply(self, data: bytes, kind: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        from urllib.parse import unquote

        if self.path == "/next":
            with ready:
                ready.wait_for(lambda: queue or finished)
                d = queue[0] | {"left": len(queue)} if queue else {"done": True}
            self.reply(json.dumps(d).encode(), "application/json")
        elif self.path.startswith("/pic?"):
            self.reply(pictures.get(unquote(self.path[5:]), b""), "image/jpeg")
        else:
            self.reply(PAGE.encode(), "text/html; charset=utf-8")

    def do_POST(self) -> None:
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with ready:
            if d["answer"] == "z":
                old = answers()
                if old:
                    last = old.pop()
                    OUT.write_text("".join(json.dumps(x) + "\n" for x in old), "utf8")
                    queue.insert(0, {"key": last["key"], "text": last["key"]})
            elif queue and queue[0]["key"] == d["key"]:
                queue.pop(0)
                with OUT.open("a", encoding="utf8") as f:
                    f.write(json.dumps({"key": d["key"], "answer": {"m": "mistake", "s": "style", "u": "unsure"}[d["answer"]]}) + "\n")
        self.reply(b"{}", "application/json")

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Page)
    print("http://127.0.0.1:8765")
    webbrowser.open("http://127.0.0.1:8765")
    server.serve_forever()
