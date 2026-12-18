"""Build index/ (text, keyword index, 1-bit vectors) from staging/library. Run with .venv python.

  python build/index.py text      extract everything to full.sqlite
  python build/index.py manuals   redo only the PDFs
  python build/index.py select    keep the useful parts in library.sqlite, the copy that ships
  python build/index.py vectors   embed the chunks marked for it (resumable, --gpu to use the graphics chip)
"""
import array, concurrent.futures as cf, http.client, json, multiprocessing as mp, re, sqlite3, subprocess, sys, time
from html.parser import HTMLParser
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from retrieval import VB, pack
ROOT = Path(__file__).resolve().parent.parent; STAGING = ROOT / "staging"; LIB = STAGING / "library"; OUT = STAGING / "index"
DB = OUT / "library.sqlite"; FULL = OUT / "full.sqlite"; CHUNK = 1000; MANUAL_ID = 10_000_000
SKIP = re.compile(r"^(references|external links|see also|further reading|notes|bibliography|footnotes|sources|citations|learn more|clinical trials|journal articles.*|patient handouts|related health topics|find an expert|statistics and research|start here|diagnosis and tests|prevention and risk factors|tools|parts|comments.*|\d+ comments?)$", re.I)
VOID = {"br","img","hr","input","meta","link","wbr","source","col","area","base","embed","track"}

class Page(HTMLParser):
    """Collects (section, text) pairs, dropping navigation, tables of links and reference lists."""
    DROP = {"script","style","nav","footer","sup","noscript","figure","button","select","form","head"}
    DROPCLS = {"navbox","reflist","mw-editsection","metadata","sidebar","toc","hatnote","navbox-styles","mw-references-wrap"}
    BLOCK = {"p","li","div","tr","dd","dt","br","table","ul","ol","blockquote"}
    def __init__(self): super().__init__(); self.out, self.sec, self.buf, self.drop, self.h = [], "", [], 0, None
    def flush(self):
        t = re.sub(r"[ \t\xa0]+", " ", "".join(self.buf)); t = re.sub(r"\s*\n\s*", "\n", t).strip(); self.buf = []
        if len(t) > 40 and not SKIP.match(self.sec): self.out.append((self.sec, t))
    def handle_starttag(self, tag, attrs):
        if self.drop:  # inside a dropped element: only nesting of the same tag matters, since HTML may omit other end tags
            if tag == self.dropped: self.drop += 1
            return
        cls = set((dict(attrs).get("class") or "").split())
        if tag in self.DROP or (tag not in VOID and cls & self.DROPCLS): self.drop, self.dropped = 1, tag; return
        if tag in ("h1","h2","h3","summary"): self.flush(); self.h = []
        elif tag in self.BLOCK: self.buf.append("\n")
        elif tag in ("td","th"): self.buf.append(" ")
    def handle_endtag(self, tag):
        if self.drop:
            if tag == self.dropped: self.drop -= 1
            return
        if tag in ("h1","h2","h3","summary") and self.h is not None: self.sec = " ".join("".join(self.h).split()); self.h = None
        elif tag in self.BLOCK: self.buf.append("\n")
    def handle_data(self, d):
        if not self.drop: (self.h if self.h is not None else self.buf).append(d)
    @classmethod
    def sections(cls, html): p = cls(); p.feed(html); p.close(); p.flush(); return p.out

def chunks(text, size=CHUNK):
    """Split on paragraph then sentence boundaries into pieces of at most `size` characters."""
    out, cur = [], ""
    for para in re.split(r"\n+", text):
        for s in re.split(r"(?<=[.!?;])\s+", para):
            while len(s) > size: out.append((cur + " " + s[:size - len(cur) - 1]).strip()); s, cur = s[size - len(cur) - 1:], ""
            if len(cur) + len(s) + 1 > size: out.append(cur.strip()); cur = ""
            cur += (" " if cur else "") + s
        cur += "\n"
    if cur.strip(): out.append(cur.strip())
    return [c for c in out if len(c) > 40]

_zim = None; _kind = ""; _prefixes = ()
def zim_init(path):
    global _zim, _kind, _prefixes
    _kind = "se" if "stackexchange" in path else ""
    _prefixes = next((tuple(z["index"].get("paths", ())) for z in zim_sources() if Path(z["dest"]).name == Path(path).name and "index" in z), ())
    from libzim.reader import Archive
    _zim = Archive(Path(path))
def zim_block(rng):
    out, errors = [], 0
    for i in range(*rng):
        try:
            e = _zim.get_entry_by_id(i)
            if e.is_redirect: continue
            it = e.get_item()
            if not it.mimetype.startswith("text/html"): continue
            if _kind == "se" and not e.path.startswith("questions/"): continue
            if _prefixes and not e.path.startswith(_prefixes): continue
            secs = [(s, c) for s, t in Page.sections(bytes(it.content).decode("utf-8", "replace")) for c in chunks(t)]
            if sum(len(c) for _, c in secs) > 200: out.append((e.path, e.title, [(s, c, None) for s, c in secs]))
        except Exception as ex:
            errors += 1
            if errors > 20: raise RuntimeError(f"too many unreadable entries, last: {ex}")
    return out
def pdf_doc(m):
    from pypdf import PdfReader
    from pdf_sections import units
    f = STAGING / m["dest"]; skip = re.compile(r"^(references|index|glossary|prepared by|species coordinator|contributed by|table of contents|contents|bibliography)\b", re.I)
    return m, len(PdfReader(f).pages), [u for u in units(f) if not skip.match(u[0]) and u[1].count(". . .") + u[1].count(".....") < 4]

def zim_sources():
    """Public packs, plus the personal-use packs listed in private/ (kept out of the repo)."""
    out = json.loads((ROOT / "build/sources-zim.json").read_text(encoding="utf-8")); priv = ROOT / "private/sources-private.json"
    return out + (json.loads(priv.read_text(encoding="utf-8")) if priv.exists() else [])

def add(db, source, path, title, kind, cat, cs):
    """Store one document. Manuals get ids from MANUAL_ID up, so they can be replaced without touching the rest."""
    lo = MANUAL_ID if kind == "pdf" else 0; hi = MANUAL_ID * 2 if kind == "pdf" else MANUAL_ID - 1
    nxt = lambda t: db.execute(f"SELECT coalesce(max(id),?)+1 FROM {t} WHERE id BETWEEN ? AND ?", (lo, lo, hi)).fetchone()[0]
    d, c = nxt("docs"), nxt("chunks"); db.execute("INSERT INTO docs VALUES(?,?,?,?,?,?)", (d, source, path, title, kind, cat))
    for o, (sec, body, page) in enumerate(cs):
        db.execute("INSERT INTO chunks VALUES(?,?,?,?)", (c + o, d, o, page)); db.execute("INSERT INTO txt VALUES(?,?,?)", (c + o, sec, body))
    return len(cs)

def build_manuals():
    db = sqlite3.connect(FULL); shelf = []
    db.executescript("DELETE FROM txt WHERE id IN (SELECT c.id FROM chunks c JOIN docs d ON d.id=c.doc WHERE d.kind='pdf'); DELETE FROM chunks WHERE doc IN (SELECT id FROM docs WHERE kind='pdf'); DELETE FROM docs WHERE kind='pdf';")
    with mp.Pool(6) as pool:
        for m, pages, cs in pool.imap(pdf_doc, json.loads((ROOT / "build/sources-manuals.json").read_text(encoding="utf-8"))):
            n = add(db, "manuals", m["dest"].removeprefix("library/"), m["title"], "pdf", m["category"], cs)
            shelf.append(dict(title=m["title"], publisher=m["publisher"], category=m["category"], link="/" + m["dest"], pages=pages))
            if n < pages: print(f"LOW TEXT {m['id']}: {pages} pages, {n} chunks", flush=True)
    for z in zim_sources():
        k = db.execute("SELECT count(*) FROM docs WHERE category=?", (z["id"],)).fetchone()[0]
        if k: shelf.append(dict(title=z["title"], publisher=z["publisher"], category="encyclopedia", zim=Path(z["dest"]).stem, articles=k))
    db.commit(); print("manual chunks", db.execute("SELECT count(*) FROM chunks WHERE id>=?", (MANUAL_ID,)).fetchone()[0]); db.close()
    (OUT / "shelf.json").write_text(json.dumps(shelf), encoding="utf-8")

def build_more():
    """Extract only the packs that full.sqlite doesn't have yet, then redo the manuals."""
    db = sqlite3.connect(FULL); have = {r[0] for r in db.execute("SELECT DISTINCT category FROM docs")}
    for z in zim_sources():
        f = STAGING / z["dest"]
        if z["id"] in have or z["license"].startswith("UNVERIFIED") or not f.exists(): continue
        from libzim.reader import Archive
        total = Archive(f).entry_count; nd = nc = 0; t = time.time()
        with mp.Pool(6, zim_init, (str(f),)) as pool:
            for docs in pool.imap(zim_block, [(i, min(i + 300, total)) for i in range(0, total, 300)]):
                for path, title, cs in docs: nc += add(db, f.stem, path, title, "zim", z["id"], cs); nd += 1
        db.commit(); print(z["id"], nd, "articles", nc, "chunks", round(time.time() - t), "s", flush=True)
    db.close(); build_manuals()

def build_text():
    OUT.mkdir(parents=True, exist_ok=True); FULL.unlink(missing_ok=True); db = sqlite3.connect(FULL)
    db.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
      CREATE TABLE docs(id INTEGER PRIMARY KEY, source TEXT, path TEXT, title TEXT, kind TEXT, category TEXT);
      CREATE TABLE chunks(id INTEGER PRIMARY KEY, doc INT, ord INT, page INT);
      CREATE TABLE txt(id INTEGER PRIMARY KEY, section TEXT, body TEXT);""")
    for z in zim_sources():
        f = STAGING / z["dest"]
        if z["license"].startswith("UNVERIFIED") or not f.exists(): print("not indexed:", z["id"]); continue
        from libzim.reader import Archive
        total = Archive(f).entry_count; nd = nc = 0; t = time.time()
        with mp.Pool(6, zim_init, (str(f),)) as pool:
            for docs in pool.imap(zim_block, [(i, min(i + 300, total)) for i in range(0, total, 300)]):
                for path, title, cs in docs: nc += add(db, f.stem, path, title, "zim", z["id"], cs); nd += 1
        print(z["id"], nd, "articles", nc, "chunks", round(time.time() - t), "s", flush=True)
    db.commit(); db.close(); build_manuals()

KEY = re.compile(r"treat|manag|first.?aid|prevent|sympt|sign|cause|toxic|poison|edib|culinary|food|uses?\b|dos(e|age|ing)|medical|adverse|side effect|contraindic|identif|diagnos|emergency|antidote|bite|safety", re.I)
REGION = re.compile(r"> (Texas|Oklahoma|New Mexico|Arkansas|Louisiana|Chihuahua|Coahuila|Nuevo Le|Tamaulipas)")

def pick(cat, rows):
    """rows: [(id, ord, section, body)]. Returns (ids to keep, ids to embed). Full articles stay readable and searchable in kiwix."""
    if cat.startswith("se-"):          # question, then the top of the answers
        return [r[0] for r in rows if r[1] < 4], [r[0] for r in rows if r[1] < 1]
    rule = next((z["index"] for z in zim_sources() if z["id"] == cat and "index" in z), None)
    if rule:                           # packs that say in their source entry how much of each page to keep and embed
        return [r[0] for r in rows if r[1] < rule["keep"]], [r[0] for r in rows if r[1] < rule["embed"]]
    if cat not in ("wikimed", "wikivoyage"): return [r[0] for r in rows], [r[0] for r in rows]
    if cat == "wikivoyage":
        near = bool(REGION.search(rows[0][3][:300])); return [r[0] for r in rows if near or r[1] < 2], [r[0] for r in rows if r[1] < (3 if near else 1)]
    keep, vec, seen = [], [], set()
    for id, o, sec, _ in rows:
        key = o >= 3 and len(keep) < 14 and bool(KEY.search(sec))
        if o < 3 or key: keep.append(id)
        if o < 2 or (key and sec not in seen and len(vec) < 6): vec.append(id); seen.add(sec)
    return keep, vec

def build_select():
    import itertools
    DB.unlink(missing_ok=True); src = sqlite3.connect(FULL); db = sqlite3.connect(DB)
    db.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
      CREATE TABLE docs(id INTEGER PRIMARY KEY, source TEXT, path TEXT, title TEXT, kind TEXT, category TEXT);
      CREATE TABLE chunks(id INTEGER PRIMARY KEY, doc INT, ord INT, page INT, vec INT);
      CREATE VIRTUAL TABLE fts_man USING fts5(title, section, body, tokenize='porter unicode61 remove_diacritics 2');
      CREATE VIRTUAL TABLE fts_enc USING fts5(title, section, body, tokenize='porter unicode61 remove_diacritics 2');""")
    db.executemany("INSERT INTO docs VALUES(?,?,?,?,?,?)", src.execute("SELECT * FROM docs")); n = v = 0
    q = src.execute("""SELECT c.id,c.ord,t.section,t.body,c.page,c.doc,d.category,d.title,d.kind FROM chunks c JOIN txt t ON t.id=c.id JOIN docs d ON d.id=c.doc ORDER BY c.id""")
    for doc, g in itertools.groupby(q, key=lambda r: r[5]):
        g = list(g); keep, vec = pick(g[0][6], [r[:4] for r in g]); ks, vs = set(keep), set(vec); n += len(ks); v += len(vs)
        for r in g:
            if r[0] in ks:
                db.execute("INSERT INTO chunks VALUES(?,?,?,?,?)", (r[0], doc, r[1], r[4], r[0] in vs))
                db.execute(f"INSERT INTO {'fts_man' if r[8] == 'pdf' else 'fts_enc'}(rowid,title,section,body) VALUES(?,?,?,?)", (r[0], r[7], r[2], r[3]))
    for t in ("fts_man", "fts_enc"): db.execute(f"INSERT INTO {t}({t}) VALUES('optimize')")
    db.commit(); db.execute("VACUUM"); db.close()
    # Keep every vector whose passage is unchanged (encyclopedia and pack ids are stable); only new or changed passages get embedded.
    want = [r[0] for r in sqlite3.connect(DB).execute("SELECT id FROM chunks WHERE vec=1 AND id<? ORDER BY id", (MANUAL_ID,))]
    old = {}
    if (OUT / "vector_ids.bin").exists():
        ids = array.array("I", (OUT / "vector_ids.bin").read_bytes()); raw = (OUT / "vectors.bin").read_bytes()
        old = {i: raw[k * VB:(k + 1) * VB] for k, i in enumerate(ids) if i < MANUAL_ID and (k + 1) * VB <= len(raw)}
        (OUT / "vector_ids.bin").unlink()
    keep = [i for i in want if i in old]
    (OUT / "vectors.bin").write_bytes(b"".join(old[i] for i in keep))
    rest = [r[0] for r in sqlite3.connect(DB).execute("SELECT id FROM chunks WHERE vec=1 ORDER BY id") if r[0] not in old or r[0] >= MANUAL_ID]
    (OUT / "vector_order.bin").write_bytes(array.array("I", keep + rest).tobytes()); print("reusing", len(keep), "vectors")
    print("kept", n, "chunks, to embed", v, "db MB", round(DB.stat().st_size / 1e6), flush=True)

def low_battery(limit=15):
    """True when running on battery at or under `limit` percent, so a long run can stop cleanly and resume later."""
    import ctypes
    class P(ctypes.Structure): _fields_ = [("ac", ctypes.c_ubyte), ("f", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("s", ctypes.c_ubyte), ("l", ctypes.c_uint32), ("t", ctypes.c_uint32)]
    p = P(); ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)); return p.ac == 0 and p.pct <= limit

def build_vectors(port=8473, batch=64, lanes=4):
    """Embed the chunks that build_select marked."""
    db = sqlite3.connect(DB); order = OUT / "vector_order.bin"
    ids = list(array.array("I", order.read_bytes())) if order.exists() else [r[0] for r in db.execute("SELECT id FROM chunks WHERE vec=1 ORDER BY id")]
    vf, idf = OUT / "vectors.bin", OUT / "vector_ids.bin"; done = vf.stat().st_size // VB if vf.exists() else 0
    with open(vf, "ab") as h: h.truncate(done * VB)
    exe = STAGING / "tools/ollama-0.40.23/lib/ollama/llama-server.exe"; env = None
    import os; env = dict(os.environ, GGML_BACKEND_PATH=str(exe.parent / "vulkan/ggml-vulkan.dll")) if "--gpu" in sys.argv else None
    srv = subprocess.Popen([exe, "-m", STAGING / "models/bge-small-en-v1.5-f16.gguf", "--embeddings", "--host", "127.0.0.1", "--port", str(port), "--offline", "--no-webui",
                            "-c", str(512 * 8), "-np", "8", "-b", "2048", "-ub", "2048", *(["-ngl", "99"] if env else ["-t", "8"])], stdout=open(ROOT / "embed.log", "wb"), stderr=subprocess.STDOUT, env=env)
    def call(block):
        marks = ",".join("?" * len(block)); con = sqlite3.connect(DB)
        q = lambda t: f"SELECT f.rowid,f.title,f.section,f.body,d.category FROM {t} f JOIN chunks c ON c.id=f.rowid JOIN docs d ON d.id=c.doc WHERE f.rowid IN ({marks})"
        # Q&A packs: the question's title and opening are what a search should match, and short texts embed four times faster
        rows = dict((r[0], f"{r[1]} {r[2]}\n{r[3]}"[:400 if r[4].startswith("se-") else 1150]) for r in con.execute(q("fts_man") + " UNION ALL " + q("fts_enc"), block * 2)); con.close()
        for size in (1150, 700, 350):  # dense text can exceed the model's 512 tokens, so shorten and retry
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
            c.request("POST", "/v1/embeddings", json.dumps({"input": [rows[i][:size] for i in block]}), {"Content-Type": "application/json"}); r = c.getresponse(); d = json.loads(r.read()); c.close()
            if r.status == 200: return b"".join(pack(x["embedding"]).to_bytes(VB, "little") for x in sorted(d["data"], key=lambda x: x["index"]))
        raise RuntimeError(d)
    try:
        import urllib.request
        for _ in range(120):
            try: urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1); break
            except OSError: time.sleep(0.5)
        t = time.time(); start = done; print("to embed", len(ids) - done, flush=True)
        with cf.ThreadPoolExecutor(lanes) as ex, open(vf, "ab") as h:
            while done < len(ids):
                if low_battery(): print("PAUSED: battery low at", done, "/", len(ids), flush=True); return
                win = [ids[i:i + batch] for i in range(done, min(done + batch * lanes * 4, len(ids)), batch)]
                for b in ex.map(call, win): h.write(b)
                h.flush(); done = min(done + batch * lanes * 4, len(ids))
                if (done // (batch * lanes * 4)) % 20 == 1: print(done, "/", len(ids), round((done - start) / (time.time() - t)), "per s", flush=True)
        idf.write_bytes(array.array("I", ids).tobytes()); print("vectors done", len(ids), round(time.time() - t), "s")
    finally: srv.kill()

if __name__ == "__main__": {"text": build_text, "manuals": build_manuals, "more": build_more, "select": build_select, "vectors": build_vectors}[sys.argv[1]]()
