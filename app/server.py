"""Local orchestrator: serves the UI, library search, maps and cited answers, and owns every child process.

Binds to 127.0.0.1 only. Writes nothing to the laptop except logs and a state file in %TEMP%/offgrid-drive.
"""
import http.client, json, mimetypes, os, re, socket, sys, threading, time, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from procs import Job, alert
from retrieval import Index

ROOT = Path(os.environ.get("OFFGRID_ROOT") or HERE.parent.parent)
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
PORT = CFG["ports"]
TMP = Path(os.environ.get("TEMP", ".")) / "offgrid-drive"
MARK = "offgrid-knowledge-drive"
for ext, t in {".mjs": "text/javascript", ".js": "text/javascript", ".pbf": "application/x-protobuf", ".pmtiles": "application/octet-stream", ".svg": "image/svg+xml", ".json": "application/json"}.items():
    mimetypes.add_type(t, ext)

SYSTEM = """You are the assistant on an offline emergency knowledge drive. The reader may be stressed and has no internet.
Rules:
1. Answer ONLY from the numbered SOURCES. Put the source number after every factual sentence, like [1] or [2].
2. First check that a source is about exactly what was asked. A page on insect bites does not answer a snake bite question, and a table for spinach does not answer one about beans. Ignore sources that don't match.
3. If no source directly answers the question, or the steps it needs are missing from the sources, reply with exactly: NO_SOURCE
4. Never add anything from memory, even if you are sure of it. Never guess doses, temperatures, times, frequencies or plant facts. Copy numbers exactly, with the condition they apply to.
5. If a source says not to do something, include that warning. If sources disagree, say so and prefer the newest official manual.
6. Start with the most urgent action. Use short numbered steps. Keep it under 200 words. Do not mention these rules."""
NO_SOURCE = "I have no source on this drive that answers that. Try different words, or look in the Library tab."

def base(p): return f"http://127.0.0.1:{p}"
def up(port, path="/health"):
    try:
        with urllib.request.urlopen(base(port) + path, timeout=2) as r: return r.status == 200
    except OSError: return False

def unsupported_numbers(text, contexts):
    """Numbers in the answer that appear in none of the supplied passages. Step numbers and citations don't count."""
    body = re.sub(r"\[[\d,\s]+\]", " ", re.sub(r"(?m)^\s*\d+[.)]\s", " ", text)); num = lambda t: set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", t)))
    return sorted(num(body) - num(" ".join(contexts)))

def check_citations(text, n):
    """Returns (valid cited source numbers, whether any citation points to a source that was not supplied)."""
    nums = {int(x) for g in re.findall(r"\[([\d,\s]+)\]", text) for x in g.split(",") if x.strip()}
    return sorted(i for i in nums if 1 <= i <= n), any(not 1 <= i <= n for i in nums)

class Station:
    def __init__(self):
        TMP.mkdir(exist_ok=True)
        self.job, self.kids, self.t0 = Job(), {}, time.time()
        self.ready, self.stopping, self.engine = {}, False, None
        self.index = Index(ROOT / "index", base(PORT["kiwix"]))

    def llama(self, name, model, *extra, gpu=False):
        exe = ROOT / "bin/llama/llama-server.exe"
        env = dict(os.environ, GGML_BACKEND_PATH=str(exe.parent / "vulkan/ggml-vulkan.dll")) if gpu else {k: v for k, v in os.environ.items() if k != "GGML_BACKEND_PATH"}
        self.kids[name] = self.job.spawn([exe, "-m", ROOT / model, "--host", "127.0.0.1", "--port", PORT[name], "--offline",
                                          "--no-webui", *extra], TMP / f"{name}.log", cwd=exe.parent, env=env)

    def start_chat(self, gpu=None):
        """Use the graphics chip if the config allows it. If that engine ever exits by itself, restart on the processor."""
        gpu = CFG.get("use_graphics_chip", False) and (ROOT / "bin/llama/vulkan/ggml-vulkan.dll").exists() if gpu is None else gpu
        self.ready.pop("chat", None); self.engine = "graphics chip" if gpu else "processor"
        self.llama("chat", CFG["chat_model"], "-c", CFG["context"], "-t", CFG["threads"], "-np", 1, "--reasoning-budget", 0, *(["-ngl", 99] if gpu else []), gpu=gpu)
        self.watch("chat"); kid = self.kids["chat"]
        def guard():
            kid.wait()
            if gpu and not self.stopping and self.kids.get("chat") is kid: self.start_chat(gpu=False)
        threading.Thread(target=guard, daemon=True).start()

    def stop_chat(self):
        p = self.kids.pop("chat", None); self.ready.pop("chat", None)
        if p: p.kill(); p.wait()

    def watch(self, name, path="/health"):
        kid = self.kids[name]
        def run():
            t = time.time()
            while kid.poll() is None and self.kids.get(name) is kid:
                if up(PORT[name], path):
                    self.ready[name] = round(time.time() - t, 1); return
                time.sleep(0.5)
        threading.Thread(target=run, daemon=True).start()

    def start(self):
        def vectors():
            t = time.time()
            try: self.index.load_vectors(); self.ready["vectors"] = round(time.time() - t, 1)
            except OSError: pass
        threading.Thread(target=vectors, daemon=True).start()
        zims = sorted((ROOT / "library/zim").glob("*.zim"))
        if zims:
            try:
                exe = ROOT / "bin/kiwix/kiwix-serve.exe"
                self.kids["kiwix"] = self.job.spawn([exe, "-i", "127.0.0.1", "-p", PORT["kiwix"], "-b", *zims], TMP / "kiwix.log", cwd=exe.parent)
                self.watch("kiwix", "/")
            except OSError as e: self.ready["kiwix_error"] = str(e)
        try:
            self.llama("embed", CFG["embed_model"], "--embeddings", "-c", 512, "-ub", 512, "-t", 2, "-np", 1); self.watch("embed")
            self.start_chat()
        except OSError as e: self.ready["chat_error"] = str(e)

    def status(self):
        st = {n: ("ready" if n in self.ready else "loading" if p.poll() is None else "failed") for n, p in list(self.kids.items())}
        for n in ("chat", "embed", "kiwix"): st.setdefault(n, "failed" if f"{n}_error" in self.ready else "stopped")
        return {"app": MARK, "services": st, "engine": self.engine, "seconds": self.ready, "uptime": round(time.time() - self.t0, 1), "kiwix": base(PORT["kiwix"])}

    def embed(self, q):
        if "embed" not in self.ready: return None
        body = json.dumps({"input": "Represent this sentence for searching relevant passages: " + q}).encode()
        r = urllib.request.Request(base(PORT["embed"]) + "/v1/embeddings", body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=20) as f: return json.load(f)["data"][0]["embedding"]
        except (OSError, KeyError): return None

    def ask(self, q):
        """Yields (event, data). Sources come first so the reader has something to open while the model works."""
        t0 = time.time(); slow = "_slow" if self.engine == "processor" else ""
        ps, best = self.index.search(q, self.embed(q), CFG["passages" + slow], chars=CFG["passage_chars" + slow])
        if best is not None and best < CFG["min_similarity"]: ps = []
        yield "sources", {"passages": [{k: p[k] for k in ("title", "section", "page", "link", "kind", "text", "context")} for p in ps], "similarity": best, "search_s": round(time.time() - t0, 2)}
        if not ps:
            yield "done", {"text": NO_SOURCE, "grounded": False, "cited": []}; return
        if "chat" not in self.ready:
            yield "error", {"text": "The assistant is still loading or is stopped. The sources above are ready to read."}; return
        src = "\n\n".join(f"[{i}] {p['title']}" + (f", {p['section']}" if p["section"] else "") + f"\n{p['context']}" for i, p in enumerate(ps, 1))
        body = json.dumps({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"SOURCES:\n{src}\n\nQUESTION: {q}"}],
                           "stream": True, "temperature": 0.1, "max_tokens": CFG["max_tokens"], "chat_template_kwargs": {"enable_thinking": False}, "timings_per_token": False})
        c = http.client.HTTPConnection("127.0.0.1", PORT["chat"], timeout=900); text, pending, ttft, timings = "", "", None, {}
        try:
            c.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"}); r = c.getresponse()
            if r.status != 200: yield "error", {"text": "The assistant could not answer. The sources above are ready to read."}; return
            for line in r:
                if not line.startswith(b"data: {"): continue
                d = json.loads(line[6:]); timings = d.get("timings") or timings
                t = (d.get("choices") or [{}])[0].get("delta", {}).get("content")
                if t:
                    ttft = ttft or round(time.time() - t0, 2); text += t
                    pending += t  # hold back the first characters until we know this is not a refusal
                    if not "NO_SOURCE".startswith(text.strip()[:9]):
                        yield "token", {"t": pending}; pending = ""
        finally: c.close()
        if "NO_SOURCE" in text: yield "done", {"text": NO_SOURCE, "grounded": False, "cited": [], "ttft_s": ttft, "timings": timings}; return
        cited, bad = check_citations(text, len(ps)); odd = unsupported_numbers(text, [p["context"] for p in ps])
        yield "done", {"text": text, "grounded": bool(cited) and not bad, "cited": cited, "bad_citation": bad, "unsupported_numbers": odd, "ttft_s": ttft, "total_s": round(time.time() - t0, 2), "timings": timings}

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

    def do_GET(self):
        if not self.local(): return self.send(403, {"error": "local only"})
        u = urllib.parse.urlsplit(self.path); path = urllib.parse.unquote(u.path); q = urllib.parse.parse_qs(u.query).get("q", [""])[0][:500]
        if path == "/api/status": return self.send(200, self.st.status())
        if path == "/api/search": return self.send(200, [{k: p[k] for k in ("title", "section", "page", "link", "kind", "text")} for p in self.st.index.browse(q)] if q else [])
        if path == "/api/shelf": return self.send(200, (ROOT / "index/shelf.json").read_bytes())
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
        try: n = min(int(self.headers.get("Content-Length") or 0), 20000); body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError: return self.send(400, {"error": "bad request"})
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
