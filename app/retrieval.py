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
    (r"\b(green|string|wax) beans?\b", "snap beans"), (r"\b(rattle|copperhead|cottonmouth|coral ?snake|snake)", "snakebite venomous snake"),
    (r"\bedib(le|ility)\b", "edible edibility"), (r"\bnorth\b.*\b(sun|stick|shadow)|\b(sun|stick|shadow)\b.*\bnorth\b", "shadow-tip method direction"),
    (r"\bstroke\b", "cerebrovascular FAST face arm speech"), (r"\bcpr\b", "cardiopulmonary resuscitation chest compressions"), (r"\bchok(e|ing)\b", "airway obstruction abdominal thrusts"),
]
# Newer first-aid doctrine replaces older advice on the same subject.
WEIGHT = {"pdf/medical/atp-4-02-11": 1.2, "pdf/medical/fm-4-25-11": 0.85}
# Guy's ruling 2026-12-18: on first aid, the 2026 Army manual wins over the 1992 and 2002 ones (they still say ice on burns).
OLD_FIRST_AID = ("pdf/medical/fm-4-25-11", "pdf/survival/fm-21-76", "pdf/survival/fm-3-05-70")
FIRST_AID = re.compile(r"burn|bleed|hemorr|wound|shock|fractur|splint|bite|sting|cpr|resusc|breath|airway|chok|hypotherm|heat|frost|first aid|injur|poison|casualt", re.I)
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

def coverage(q, text):
    """Share of the question's own content words that appear in the text, matched on word stems."""
    stem = lambda w: w[:6] if len(w) > 6 else w.rstrip("s")
    want = {stem(w) for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in STOP and len(w) > 2}
    have = {stem(w) for w in re.findall(r"[a-z0-9]+", text.lower())}; low = text.lower()
    return sum(w in have or (len(w) > 4 and w in low) for w in want) / len(want) if want else 1.0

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

    def extend(self, p, chars, taken):
        """Add the text that follows a passage, so a procedure isn't cut off halfway. Marks every chunk it used."""
        text, i = p["text"], p["id"]; taken.add(i)
        while len(text) < chars:
            r = self.db().execute("SELECT id, page FROM chunks WHERE id=? AND doc=?", (i + 1, p["doc"])).fetchone()
            n = self.rows([r[0]]).get(r[0]) if r else None
            qa = "stackexchange" in p["source"]   # on a Q&A page the answers follow the question in their own section
            if not n or (not qa and re.sub(r" \(part .*", "", n["section"]) != re.sub(r" \(part .*", "", p["section"])) or r[0] in taken: break  # same section only
            i = r[0]; taken.add(i); text += "\n" + (f"[{n['section']}]\n" if n["section"] != p["section"] else "") + n["text"]
        return text[:max(chars, len(p["text"]))]

    def search(self, q, vec=None, final=5, per_doc=2, chars=0, rerank=None):
        """Fused search. Returns (passages, best_similarity). With chars, each passage also gets "context": itself plus what follows."""
        dense = self.dense(vec) if vec else []
        best = dense[0][1] if dense else None
        fused = rrf([(1.0, self.keyword(q)), (1.0, self.keyword(q, 40, "fts_man")), (1.2, [i for i, _ in dense])])
        rows = self.rows(sorted(fused, key=fused.get, reverse=True)[:80])
        for i, p in rows.items():
            w = next((v for k, v in WEIGHT.items() if p["path"].startswith(k)), 1.0)
            if p["path"].startswith(OLD_FIRST_AID) and FIRST_AID.search(p["section"] + " " + p["text"][:300]): w *= 0.8
            p["score"] = round(fused[i] * w * (0.5 + coverage(q, f"{p['title']} {p['section']} {p['text']}")), 5)
        order = sorted(rows.values(), key=lambda p: -p["score"])
        if rerank:   # a reranker model reads the top 24 against the question; ties keep the fused order
            top = order[:24]; got = rerank(top)
            if got: order = [top[i] for i in sorted(range(len(top)), key=lambda i: -got.get(i, -99))] + order[24:]
        order = [p for p in order if not p["path"].startswith("questions/tagged")]      # forum index pages are not answers
        # Official manuals come first. Forum threads are far more numerous and would otherwise crowd them out on safety questions.
        official = [p for p in sorted(rows.values(), key=lambda p: -p["score"]) if p["kind"] == "pdf" and coverage(q, f"{p['title']} {p['section']} {p['text']}") >= 0.5][:3]
        order = official + [p for p in order if all(p is not o for o in official)]
        out, count, taken = [], {}, set()
        for p in order:
            if p["id"] in taken or count.get(p["doc"], 0) >= per_doc: continue
            count[p["doc"]] = count.get(p["doc"], 0) + 1
            if chars: p["context"] = self.extend(p, int(chars * 1.6) if len(out) < 2 else chars, taken)  # long procedures need more room in the top two
            out.append(p)
            if len(out) >= final: break
        return out, best

    def browse(self, q, n=40):
        """Library search: keyword only, one hit per document. Works with every model stopped."""
        ids = self.keyword(q, 25, "fts_man") + self.keyword(q, 80); rows = self.rows(list(dict.fromkeys(ids))); seen, out = set(), []
        for i in ids:
            p = rows.get(i)
            if p and p["doc"] not in seen:
                seen.add(p["doc"]); out.append(p)
        return out[:n]
