"""Local orchestrator: serves the UI, library search, maps and cited answers, and owns every child process.

Binds to 127.0.0.1 only. Writes nothing to the laptop except logs and a state file in %TEMP%/offgrid-drive.
"""
import http.client, json, secrets, mimetypes, os, re, socket, sys, threading, time, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from procs import Job, alert
from retrieval import Index
from verify import check

ROOT = Path(os.environ.get("OFFGRID_ROOT") or HERE.parent.parent)
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
PORT = CFG["ports"]
if os.environ.get("OFFGRID_PORT_SHIFT"):  # for testing next to a running drive
    PORT = {k: v + int(os.environ["OFFGRID_PORT_SHIFT"]) for k, v in PORT.items()}
TMP = Path(os.environ.get("TEMP", ".")) / "offgrid-drive"
MARK = "offgrid-knowledge-drive"
KEY = secrets.token_urlsafe(24)   # per run: other web pages in the browser can't use the model servers
for ext, t in {".mjs": "text/javascript", ".js": "text/javascript", ".pbf": "application/x-protobuf", ".pmtiles": "application/octet-stream", ".svg": "image/svg+xml", ".json": "application/json"}.items():
    mimetypes.add_type(t, ext)

SYSTEM = """You are the assistant on an offline emergency knowledge drive. The reader may be stressed and has no internet.
You are given numbered source cards. Each card has a TITLE, a SECTION and its TEXT. You report what the cards say. You never add anything from memory, even if you are sure of it."""
PICK = """Step 1. Which cards are about exactly what is asked?
- Same subject only: an insect bite card does not match a snake bite question, and a spinach card does not match a question about beans.
- The card's TEXT must contain the actual answer, not only mention the subject.
Reply with the matching card numbers only, best first, at most 3, like: 2, 4
If none match, reply: NONE"""
ANSWER = """Step 2. Answer the question using only card{s} {cards}.
- For a task, follow the ONE card with the most complete steps. Give at most 8 numbered steps in that card's order. Don't mix steps from different cards.
- For a fact, answer it in the first sentence. Add only what the reader needs to act safely.
- Write one sentence per line. End every line with its card number, like [{first}].
- Stay close to the card's own wording, and keep the card's own name for the plant, animal, food or injury.
- Copy numbers exactly, with the condition they apply to (size, altitude, strength, age).
- Include the card's warnings about what not to do.
- If cards disagree on first aid, follow the newest manual (ATP 4-02.11, 2026) and leave out the older advice.
- Leave out history, statistics and anything that doesn't answer the question. Never write the word "card".
If the cards turn out not to answer it, reply with exactly: NO_SOURCE"""
NO_SOURCE = "I have no source on this drive that answers that. Try different words, or look in the Library tab."

def base(p): return f"http://127.0.0.1:{p}"
def up(port, path="/health"):
    try:
        with urllib.request.urlopen(base(port) + path, timeout=2) as r: return r.status == 200
    except OSError: return False

class Station:
    def __init__(self):
        TMP.mkdir(exist_ok=True)
        self.job, self.kids, self.t0 = Job(), {}, time.time()
        self.ready, self.stopping, self.engine = {}, False, None
        self.specs, self.restarts, self.was_ready = {}, {}, set()
        self.index = Index(ROOT / "index", base(PORT["kiwix"]))

    def llama(self, name, model, *extra, gpu=False):
        exe = ROOT / "bin/llama/llama-server.exe"
        env = dict(os.environ, GGML_BACKEND_PATH=str(exe.parent / "vulkan/ggml-vulkan.dll")) if gpu else {k: v for k, v in os.environ.items() if k != "GGML_BACKEND_PATH"}
        self.specs[name] = (model, extra, gpu)
        self.kids[name] = self.job.spawn([exe, "-m", ROOT / model, "--host", "127.0.0.1", "--port", PORT[name], "--offline",
                                          "--no-webui", "--api-key", KEY, *extra], TMP / f"{name}.log", cwd=exe.parent, env=env)

    def start_chat(self, gpu=None):
        """Use the graphics chip if the config allows it. If that engine ever exits by itself, restart on the processor."""
        gpu = CFG.get("use_graphics_chip", False) and (ROOT / "bin/llama/vulkan/ggml-vulkan.dll").exists() if gpu is None else gpu
        self.ready.pop("chat", None); self.engine = "graphics chip" if gpu else "processor"
        self.llama("chat", CFG["chat_model"], "-c", CFG["context"], "-t", CFG["threads"], "-np", 1, "--reasoning-budget", 0, *(["-ngl", 99] if gpu else []), gpu=gpu)
        self.watch("chat")

    def stop_chat(self):
        p = self.kids.pop("chat", None); self.ready.pop("chat", None)
        if p: p.kill(); p.wait()

    def watch(self, name, path="/health"):
        kid = self.kids[name]
        def run():
            t = time.time()
            while kid.poll() is None and self.kids.get(name) is kid:
                if up(PORT[name], path):
                    self.ready[name] = round(time.time() - t, 1); self.was_ready.add(name); return
                time.sleep(0.5)
        threading.Thread(target=run, daemon=True).start()

    def start_kiwix(self):
        zims = sorted((ROOT / "library/zim").glob("*.zim")); exe = ROOT / "bin/kiwix/kiwix-serve.exe"
        if zims:
            self.kids["kiwix"] = self.job.spawn([exe, "-i", "127.0.0.1", "-p", PORT["kiwix"], "-b", *zims], TMP / "kiwix.log", cwd=exe.parent)
            self.watch("kiwix", "/")

    def supervise(self):
        """Bring back any engine that stops by itself, for example when the drive drops out for a moment.
        An engine that had been working restarts the same way; a chat model that never got going on the graphics chip falls back to the processor."""
        while not self.stopping:
            time.sleep(3)
            for name, kid in list(self.kids.items()):
                if kid.poll() is None or self.kids.get(name) is not kid: continue
                self.ready.pop(name, None)
                if not (ROOT / "bin/llama/llama-server.exe").exists() or self.restarts.get(name, 0) >= 5: continue   # drive away: wait for it
                self.restarts[name] = self.restarts.get(name, 0) + 1; time.sleep(2)
                try:
                    if name == "chat": self.start_chat(gpu=self.specs[name][2] if name in self.was_ready else False)
                    elif name == "kiwix": self.start_kiwix()
                    else: model, extra, gpu = self.specs[name]; self.llama(name, model, *extra, gpu=gpu); self.watch(name)
                except OSError: pass

    def late_engines(self, gpu):
        """The reranker and the voice model load after the chat model, so they never slow its start."""
        if not self.stopping and (ROOT / CFG.get("rerank_model", "-")).is_file():
            self.llama("rerank", CFG["rerank_model"], "--reranking", "-c", 8192, "-ub", 8192, "-b", 8192, "-np", 1, "-t", 2, *(["-ngl", 99] if gpu else []), gpu=gpu); self.watch("rerank")
        if not self.stopping and (ROOT / CFG.get("voice_model", "-")).is_file():
            self.llama("voice", CFG["voice_model"], "--mmproj", ROOT / CFG["voice_mmproj"], "-c", 4096, "-np", 1, "-t", 4, *(["-ngl", 99] if gpu else []), gpu=gpu); self.watch("voice")

    def start(self):
        def vectors():
            t = time.time()
            try: self.index.load_vectors(); self.ready["vectors"] = round(time.time() - t, 1)
            except OSError: pass
        threading.Thread(target=vectors, daemon=True).start()
        try: self.start_kiwix()
        except OSError as e: self.ready["kiwix_error"] = str(e)
        threading.Thread(target=self.supervise, daemon=True).start()
        try:
            self.llama("embed", CFG["embed_model"], "--embeddings", "-c", 512, "-ub", 512, "-t", 2, "-np", 1); self.watch("embed")
            self.chat_waiting = True
            def chat_later():
                """The model is the biggest read from a slow stick. Let the library and maps open first, then load it."""
                t = time.time()
                while time.time() - t < 20 and not ("kiwix" in self.ready or "kiwix" not in self.kids):
                    time.sleep(0.25)
                try: self.index.keyword("first aid"); self.index.keyword("first aid", 5, "fts_man")   # touch the index once before the model's big read
                except Exception: pass
                try:
                    if not self.stopping: self.start_chat()
                except OSError as e: self.ready["chat_error"] = str(e)
                finally: self.chat_waiting = False
                t = time.time()
                while not self.stopping and "chat" not in self.ready and time.time() - t < 600: time.sleep(1)
                gpu = self.engine == "graphics chip"
                try: self.late_engines(gpu)
                except OSError: pass
            threading.Thread(target=chat_later, daemon=True).start()
        except OSError as e: self.ready["chat_error"] = str(e)

    def status(self):
        st = {n: ("ready" if n in self.ready else "loading" if p.poll() is None else "failed") for n, p in list(self.kids.items())}
        if getattr(self, "chat_waiting", False): st["chat"] = "loading"
        for n in ("chat", "embed", "kiwix", "rerank", "voice"): st.setdefault(n, "failed" if f"{n}_error" in self.ready else "stopped")
        return {"app": MARK, "services": st, "engine": self.engine, "seconds": self.ready, "uptime": round(time.time() - self.t0, 1), "kiwix": base(PORT["kiwix"])}

    def embed(self, q):
        if "embed" not in self.ready: return None
        body = json.dumps({"input": "Represent this sentence for searching relevant passages: " + q}).encode()
        r = urllib.request.Request(base(PORT["embed"]) + "/v1/embeddings", body, {"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
        try:
            with urllib.request.urlopen(r, timeout=20) as f: return json.load(f)["data"][0]["embedding"]
        except (OSError, KeyError): return None

    def rerank(self, q, passages):
        """Scores each passage against the question with the reranker model. Returns None if it isn't running."""
        if "rerank" not in self.ready or not passages: return None
        body = json.dumps({"query": q, "documents": [f"{p['title']} — {p['section']}\n{p['text'][:1200]}" for p in passages], "top_n": len(passages)}).encode()
        r = urllib.request.Request(base(PORT["rerank"]) + "/v1/rerank", body, {"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
        try:
            with urllib.request.urlopen(r, timeout=60) as f: return {x["index"]: x["relevance_score"] for x in json.load(f)["results"]}
        except (OSError, KeyError, ValueError): return None

    def transcribe(self, wav_b64):
        """Speech to text with the voice model. Returns text, or None if voice isn't running."""
        if "voice" not in self.ready: return None
        # Qwen3-ASR is a speech recognizer, not a chat model: given audio alone it writes down the words and never answers them.
        body = json.dumps({"messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": wav_b64, "format": "wav"}}]}], "temperature": 0, "max_tokens": 200}).encode()
        r = urllib.request.Request(base(PORT["voice"]) + "/v1/chat/completions", body, {"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
        try:
            with urllib.request.urlopen(r, timeout=120) as f: text = json.load(f)["choices"][0]["message"]["content"]
            return re.sub(r"^\s*(language \w+)?\s*(<asr_text>)?", "", text).strip()
        except (OSError, KeyError, ValueError): return None

    def chat(self, messages, max_tokens, stream=False):
        """Yields (text piece, timings). The server keeps the shared start of the conversation, so step 2 doesn't re-read the cards."""
        body = json.dumps({"messages": messages, "stream": stream, "temperature": 0, "max_tokens": max_tokens, "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}})
        c = http.client.HTTPConnection("127.0.0.1", PORT["chat"], timeout=900)
        try:
            c.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json", "Authorization": "Bearer " + KEY}); r = c.getresponse()
            if r.status != 200: raise OSError(r.read(300))
            if not stream: d = json.load(r); yield d["choices"][0]["message"]["content"] or "", d.get("timings", {}); return
            for line in r:
                if line.startswith(b"data: {"): d = json.loads(line[6:]); yield (d.get("choices") or [{}])[0].get("delta", {}).get("content") or "", d.get("timings") or {}
        finally: c.close()

    def ask(self, q):
        """Yields (event, data): the sources found, then the answer as it is written, then the checked answer."""
        t0 = time.time(); slow = "_slow" if self.engine == "processor" else ""
        ps, best = self.index.search(q, self.embed(q), CFG["passages" + slow], chars=CFG["passage_chars" + slow], rerank=lambda cands: self.rerank(q, cands))
        yield "sources", {"passages": [{k: p[k] for k in ("title", "section", "page", "link", "kind", "text", "context")} for p in ps], "similarity": best, "search_s": round(time.time() - t0, 2)}
        none = {"text": NO_SOURCE, "grounded": False, "cited": [], "lines": [], "removed": 0}
        if not ps: yield "done", none; return
        if "chat" not in self.ready:
            yield "error", {"text": "The assistant is still loading or is stopped. The sources above are ready to read."}; return
        cards = "\n\n".join(f"CARD {i}\nTITLE: {p['title']}" + (f", page {p['page']}" if p["page"] else "") + (f"\nSECTION: {p['section']}" if p["section"] else "") + f"\nTEXT: {p['context']}" for i, p in enumerate(ps, 1))
        talk = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"{cards}\n\nQUESTION: {q}\n\n{PICK}"}]
        try:
            picked, _ = next(self.chat(talk, 12)); use = list(dict.fromkeys(int(n) for n in re.findall(r"\d+", picked) if 1 <= int(n) <= len(ps)))[:3]
            if not use: yield "done", none | {"picked": [], "total_s": round(time.time() - t0, 2)}; return
            yield "picked", {"cards": use}
            names = ", ".join(map(str, use)); talk += [{"role": "assistant", "content": names}, {"role": "user", "content": ANSWER.format(s="s" * (len(use) > 1), cards=names, first=use[0])}]
            text, pending, ttft, timings = "", "", None, {}
            for t, tm in self.chat(talk, CFG["max_tokens"], stream=True):
                timings = tm or timings
                if not t: continue
                ttft = ttft or round(time.time() - t0, 2); text += t; pending += t  # hold back the start until we know this isn't a refusal
                if not "NO_SOURCE".startswith(text.strip()[:9]): yield "token", {"t": pending}; pending = ""
        except (OSError, ValueError, KeyError):
            yield "error", {"text": "The assistant could not answer. The sources above are ready to read."}; return
        extra = {"picked": use, "ttft_s": ttft, "total_s": round(time.time() - t0, 2), "timings": timings, "draft": text}
        if "NO_SOURCE" in text: yield "done", none | extra; return
        lines = check(text, {i: f"{ps[i - 1]['title']} {ps[i - 1]['section']}\n{ps[i - 1]['context']}" for i in range(1, len(ps) + 1)}, q); kept = [l for l in lines if l["ok"]]
        if not any(l["cites"] for l in kept): yield "done", none | extra | {"lines": lines, "removed": len(lines)}; return
        yield "done", {"text": "\n".join(l["text"] for l in kept), "grounded": True, "cited": sorted({c for l in kept for c in l["cites"]}), "lines": lines, "removed": sum(not l["ok"] and not l.get("repeat") for l in lines)} | extra

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; st = None; done = None
    def log_message(self, *a): pass

    def local(self):
        """Refuse other sites and DNS-rebinding: only this page on this machine may call the API."""
        ok = {f"127.0.0.1:{PORT['ui']}", f"localhost:{PORT['ui']}"}; o = self.headers.get("Origin")
        return self.headers.get("Host") in ok and (o is None or o.removeprefix("http://") in ok)

    def send(self, code, body=b"", ctype="application/json"):
        if not isinstance(body, bytes): body = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

    def handle_one_request(self):
        try: super().handle_one_request()
        except (ConnectionError, TimeoutError): self.close_connection = True
        except Exception as e:                      # a bug in one request must not take the page down or hang the browser
            try: self.send(500, {"error": "something went wrong on the drive; try again"})
            except Exception: pass
            self.close_connection = True
            try:
                with open(TMP / "errors.log", "a", encoding="utf-8") as f: f.write(f"{time.strftime('%H:%M:%S')} {self.path} {type(e).__name__}: {e}\n")
            except OSError: pass

    def do_GET(self):
        if not self.local(): return self.send(403, {"error": "local only"})
        u = urllib.parse.urlsplit(self.path); path = urllib.parse.unquote(u.path); q = urllib.parse.parse_qs(u.query).get("q", [""])[0][:500]
        if path == "/api/status": return self.send(200, self.st.status())
        if path == "/api/search": return self.send(200, [{k: p[k] for k in ("title", "section", "page", "link", "kind", "text")} for p in self.st.index.browse(q)] if q else [])
        if path == "/api/shelf": return self.send(200, (ROOT / "index/shelf.json").read_bytes())
        if path == "/api/cards": return self.send(200, (ROOT / "index/cards.json").read_bytes())
        if path == "/": path = "/ui/index.html"
        top = path.split("/")[1]
        if top not in ("ui", "library", "maps") and path not in ("/MANIFEST.csv", "/READ_ME_FIRST.txt"): return self.send(404, {"error": "not found"})
        f = (ROOT / path.lstrip("/")).resolve()
        if not (f.is_relative_to((ROOT / top).resolve())) or not f.is_file(): return self.send(404, {"error": "not found"})
        self.file(f)

    def file(self, f):
        size = f.stat().st_size; a, b = 0, size - 1; m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m[1] or m[2]):
            if m[1]: a, b = int(m[1]), min(int(m[2] or b), b)
            else: a = max(0, size - int(m[2]))
            if a > b or a >= size:
                self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.send_header("Content-Length", "0"); self.end_headers(); return
        self.send_response(206 if m else 200); self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(max(0, b - a + 1))); self.send_header("Cache-Control", "no-cache")
        if m: self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        with open(f, "rb") as h:
            h.seek(a); left = b - a + 1
            while left > 0 and (c := h.read(min(left, 1 << 18))): self.wfile.write(c); left -= len(c)

    def do_POST(self):
        if not self.local(): return self.send(403, {"error": "local only"})
        try: n = min(int(self.headers.get("Content-Length") or 0), 8_000_000 if self.path == "/api/transcribe" else 20000); body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError: return self.send(400, {"error": "bad request"})
        lst = lambda v: v if isinstance(v, list) else []
        if not isinstance(body, dict): return self.send(400, {"error": "bad request"})
        if self.path == "/api/transcribe":
            return self.send(200, {"text": self.st.transcribe(str(body.get("wav", "")))})
        if self.path == "/api/feedback":   # kept on the drive, so the search rules can be improved from real use
            rec = {k: str(body.get(k, ""))[:2000] for k in ("q", "answer", "verdict", "note")} | {"cited": [c for c in lst(body.get("cited")) if isinstance(c, int)][:6], "sources": [str(x)[:200] for x in lst(body.get("sources"))[:6]], "time": time.strftime("%Y-%m-%d %H:%M")}
            try:
                with open(ROOT / "index/feedback.jsonl", "a", encoding="utf-8") as f: f.write(json.dumps(rec) + "\n")
                return self.send(200, {"saved": True})
            except OSError: return self.send(200, {"saved": False})
        if self.path == "/api/stop": self.send(200, {"stopping": True}); self.done.set(); return
        if self.path == "/api/model/stop": self.st.stop_chat(); return self.send(200, self.st.status())
        if self.path == "/api/model/start":
            if "chat" not in self.st.kids: self.st.start_chat()
            return self.send(200, self.st.status())
        q = str(body.get("q", "")).strip()[:1000]
        if self.path != "/api/ask" or not q: return self.send(400, {"error": "ask a question"})
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Connection", "close"); self.end_headers(); self.close_connection = True
        try:
            for ev, d in self.st.ask(q): self.wfile.write(f"event: {ev}\ndata: {json.dumps(d)}\n\n".encode()); self.wfile.flush()
        except (ConnectionError, TimeoutError): pass

class Server(ThreadingHTTPServer):
    daemon_threads = True; allow_reuse_address = False

def already_running():
    try:
        with urllib.request.urlopen(base(PORT["ui"]) + "/api/status", timeout=3) as r: return json.load(r).get("app") == MARK
    except (OSError, ValueError): return False

def port_busy(p):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try: s.bind(("127.0.0.1", p)); return False
        except OSError: return True

def main(browser=True):
    if already_running():
        if browser: webbrowser.open(base(PORT["ui"]))
        return 0
    busy = [p for p in PORT.values() if port_busy(p)]
    if busy:
        alert(f"Another program on this laptop is using port {busy[0]}, so the drive can't start.\n\nRestart the laptop, then double-click START again."); return 1
    Handler.st, Handler.done = Station(), threading.Event()
    srv = Server(("127.0.0.1", PORT["ui"]), Handler); threading.Thread(target=srv.serve_forever, daemon=True).start()
    (TMP / "state.json").write_text(json.dumps({"pid": os.getpid()})); Handler.st.start()
    if browser: webbrowser.open(base(PORT["ui"]))
    Handler.done.wait(); Handler.st.stopping = True; srv.shutdown()
    for p in list(Handler.st.kids.values()): p.kill()
    for p in Handler.st.kids.values(): p.wait(10)
    (TMP / "state.json").unlink(missing_ok=True); return 0

if __name__ == "__main__": sys.exit(main("--no-browser" not in sys.argv))
