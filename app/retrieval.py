"""Hybrid search over index/: SQLite FTS5 (BM25) plus 1-bit dense vectors. Standard library only."""
import heapq, os, re, sqlite3, threading, urllib.parse
from pathlib import Path

STOP = set("a an and are as at be but by can do does for from how i if in into is it its me my of on or "
           "should so some that the their them then there these they this to use was we what when where which "
           "who why will with would you your about tell explain need help".split())
EXPAND = [
    (r"\bheart attack\b", "myocardial infarction"), (r"\bheat ?stroke\b", "hyperthermia heat injury"),
    (r"\bnose ?bleeds?\b", "epistaxis"), (r"\bpoison (oak|ivy|sumac)\b", "urushiol dermatitis"),
    (r"\b(power (outage|cut)|power is out|blackout)\b", "outage generator refrigerator"),
    (r"\b(purify|clean|treat|safe) (the )?water\b|\bwater (safe|purif)", "disinfection boil bleach"),
    (r"\bcut\b|\bbleeding\b", "wound hemorrhage pressure dressing"), (r"\bsnake ?bites?\b", "envenomation venom"),
    (r"\bcann?ing\b", "home canning pressure canner"), (r"\bwalkie|two.way radio\b", "FRS GMRS"),
]
DIMS = 384
VB = DIMS // 8

def pack(vec):
    """Sign-quantise a float vector to an int of DIMS bits."""
    n = 0
    for i, x in enumerate(vec):
        if x > 0:
            n |= 1 << i
    return n

def fts_query(q):
    for pat, extra in EXPAND:
        if re.search(pat, q, re.I):
            q += " " + extra
    words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in STOP and len(w) > 1]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words[:24]))

def rrf(lists, k=60):
    s = {}
    for weight, ids in lists:
        for r, i in enumerate(ids):
            s[i] = s.get(i, 0) + weight / (k + r + 1)
    return s

class Index:
    def __init__(self, folder, kiwix_url="http://127.0.0.1:8461"):
        self.path = Path(folder); self.kiwix = kiwix_url; self._l = threading.local()
        self.vecs, self.vec_ids = [], []

    def db(self):
        if not hasattr(self._l, "db"):
            uri = "file:" + urllib.parse.quote(str(self.path / "library.sqlite").replace("\\", "/")) + "?mode=ro&immutable=1"
            self._l.db = sqlite3.connect(uri, uri=True)
        return self._l.db

    def load_vectors(self):
        raw = (self.path / "vectors.bin").read_bytes(); ids = (self.path / "vector_ids.bin").read_bytes()
        f = int.from_bytes
        self.vec_ids = memoryview(ids).cast("I")
        self.vecs = [f(raw[i:i + VB], "little") for i in range(0, len(raw), VB)]

    def keyword(self, q, n=60, table="fts_enc"):
        """table is fts_man (government manuals) or fts_enc (encyclopedia and travel articles)."""
        m = fts_query(q)
        return [r[0] for r in self.db().execute(f"SELECT rowid FROM {table} WHERE {table} MATCH ? ORDER BY bm25({table},4.0,2.0,1.0) LIMIT ?", (m, n))] if m else []

    def dense(self, vec, n=60):
        """Returns [(chunk_id, similarity 0..1)]; similarity is the share of matching sign bits."""
        if not self.vecs:
            return []
        q = pack(vec); d = [(q ^ v).bit_count() for v in self.vecs]
        return [(self.vec_ids[i], 1 - d[i] / DIMS) for i in heapq.nsmallest(n, range(len(d)), key=d.__getitem__)]

    def rows(self, ids):
        out = {}
        if ids:
            marks = ",".join(map(str, map(int, ids)))
            for r in self.db().execute(" UNION ALL ".join(f"""SELECT f.rowid,f.title,f.section,f.body,c.page,d.id,d.path,d.kind,d.source
                FROM {t} f JOIN chunks c ON c.id=f.rowid JOIN docs d ON d.id=c.doc WHERE f.rowid IN ({marks})""" for t in ("fts_man", "fts_enc"))):
                out[r[0]] = dict(id=r[0], title=r[1], section=r[2], text=r[3], page=r[4], doc=r[5], path=r[6], kind=r[7], source=r[8])
                out[r[0]]["link"] = self.link(out[r[0]])
        return out

    def link(self, p):
        if p["kind"] == "pdf":
            return "/library/" + urllib.parse.quote(p["path"]) + (f"#page={p['page']}" if p["page"] else "")
        return f"{self.kiwix}/content/{p['source']}/{urllib.parse.quote(p['path'])}"

    def search(self, q, vec=None, final=5, per_doc=2):
        """Fused search. Returns (passages, best_similarity). Government manuals get their own keyword lane."""
        dense = self.dense(vec) if vec else []
        best = dense[0][1] if dense else None
        fused = rrf([(1.0, self.keyword(q)), (1.0, self.keyword(q, 30, "fts_man")), (1.2, [i for i, _ in dense])])
        order = sorted(fused, key=fused.get, reverse=True)[:60]
        rows = self.rows(order); out, count = [], {}
        for i in order:
            p = rows.get(i)
            if not p or count.get(p["doc"], 0) >= per_doc:
                continue
            count[p["doc"]] = count.get(p["doc"], 0) + 1
            p["score"] = round(fused[i], 5); out.append(p)
            if len(out) >= final:
                break
        return out, best

    def browse(self, q, n=40):
        """Library search: keyword only, one hit per document. Works with every model stopped."""
        ids = self.keyword(q, 25, "fts_man") + self.keyword(q, 200); rows = self.rows(list(dict.fromkeys(ids))); seen, out = set(), []
        for i in ids:
            p = rows.get(i)
            if p and p["doc"] not in seen:
                seen.add(p["doc"]); out.append(p)
        return out[:n]
