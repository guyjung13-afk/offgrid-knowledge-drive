"""Check an answer line by line against the passages it cites. Plain text matching, no model involved."""
import re
from retrieval import STOP
WORDS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"fifteen": "15", "twenty": "20", "thirty": "30", "forty": "40", "sixty": "60", "half": "1/2"}
FILL = STOP | set(WORDS) | set("must use uses using used follow follows instead several thoroughly thorough check checks result resulting mixture approximately about around simply just always usually often generally first next last again still even these those there here which while whether either per least most less more much many few lot lots following provides include includes including such example called known person people someone casualty victim patient yourself area part parts thing things way ways step steps follow following provide provided important help needed need well good best may might also make sure ensure keep get take put using used use any all very until then than more most such other have has had been being both each into onto over under after before while during if when without within between only not no never avoid don t s immediately example e g".split())
NEG = re.compile(r"\b(not|no|don['’]t|never|avoid\w*|unsafe|cannot|can['’]t|isn['’]t|won['’]t|without)\b", re.I)          # the line itself is a warning
ORDER = re.compile(r"(?:^|[.;:!?•\n—,-]\s*|\b(?:and|but|should|must|you)\s+)(?:do not|don['’]t|never|avoid(?:ing)?|not)\s+(?!have\b|need\b)", re.I)   # the source forbids something
# A one-word warning ("avoiding ice") only counts for things that do harm when used wrongly in first aid.
HAZARD = {"ice", "heat", "alcohol", "butter", "oil", "grease", "tourniq", "aspirin", "salt", "sugar", "whiskey", "tobacco", "caffein", "vinegar", "bleach", "seawat", "urine"}
CITE = re.compile(r"\[([\d,\s]+)\]")

def stem(w):
    w = re.sub(r"(ing|edly|ed|es|s|ly|ies|y|e)$", "", w) if len(w) > 4 else w.rstrip("s")
    return w[:7]
def stems(t): return {stem(w) for w in re.findall(r"[a-z]{3,}", t.lower()) if w not in FILL}
def numbers(t):
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t.lower()); t = re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: WORDS[m[1]], t)
    t = t.replace("½", " 1/2").replace("¼", " 1/4").replace("¾", " 3/4")
    return {n.rstrip(".").lstrip("0") or "0" for n in re.findall(r"\d+/\d+|\d+(?:\.\d+)?", t)}
def sentences(t): return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n(?=[•\-–—(]|\d+[.)]|[A-Z])", t) if len(s.strip()) > 3]

def best_window(line, passage, span=4):
    """The few neighbouring sentences of the passage that share most words with the line. Returns (share 0..1, text)."""
    want = stems(line); sents = sentences(passage); best = (0.0, "")
    if not want: return 1.0, ""
    for i in range(len(sents)):
        for n in range(1, span + 1):
            w = " ".join(sents[i:i + n]); share = len(want & stems(w)) / len(want)
            if share > best[0] + 0.04 * (n > 1): best = (share, w)
    return best

def contradicts(line, passage):
    """True if the passage says not to do the very thing the line tells the reader to do."""
    if NEG.search(line): return False
    mine = stems(line)
    for m in ORDER.finditer(passage):
        raw = passage[m.end():m.end() + 160].replace("\n", " ").split()
        if raw and raw[0].lower() in ("be", "been", "less", "more", "than", "the", "a", "an", "only", "always", "exceed"): continue
        clause = re.split(r"[.;:!?•\n]|,| or | because | unless | as it | if | to prevent | to avoid | so that ", passage[m.end():m.end() + 160].replace("\n", " "))[0]; words = [stem(w) for w in re.findall(r"[a-z]{3,}", " ".join(clause.split()[:7]).lower()) if w not in FILL]; theirs = set(words)
        if theirs and (len(theirs) >= 2 or theirs <= HAZARD) and words[0] in mine and len(theirs & mine) / len(theirs) >= 0.8: return True
    return False

def names(q):
    """Two-word names in the question, like "water hemlock" or "green beans"."""
    w = re.findall(r"[a-z]+", q.lower()); return {(stem(a), stem(b)) for a, b in zip(w, w[1:]) if len(a) > 3 and len(b) > 3 and a not in FILL and b not in FILL}

def swapped_name(line, passage, q):
    """A name from the question that the line uses, where the source talks about the same kind of thing under another name
    (water hemlock written for poison hemlock). Names whose last word the source never uses, like "pint jars", are left alone."""
    def pairs(t, gap=1): w = [stem(x) for x in re.findall(r"[a-z]+", t.lower())]; return {frozenset(p) for g in range(1, gap + 1) for p in zip(w, w[g:])}
    have = stems(passage)
    return any(frozenset(n) in pairs(line) and frozenset(n) not in pairs(passage, 3) and n[1] in have for n in names(q))

def new_words(line, passage, q):
    """Content words in the line that appear nowhere in the source or the question, such as "ice" added to a burn answer."""
    return stems(line) - stems(passage) - stems(q)

def pieces(text):
    """One claim per piece: split lines after each citation, keeping the list number with the first piece."""
    for line in text.split("\n"):
        for p in re.split(r"(?<=\])[.;]?\s+(?=[A-Z*])", line.strip()):
            if p.strip(" ."): yield p.strip()

def check(text, contexts, q="", need=0.55):
    """contexts: {source number: passage}. Returns [{text, cites, ok, why, quote}] for every claim in the answer."""
    out = []
    for line in pieces(text):
        cites = sorted({int(x) for g in CITE.findall(line) for x in g.split(",") if x.strip()}); body = re.sub(r"^\s*(\d+[.)]|[-*•])\s+", "", CITE.sub("", line)).replace("**", "").strip()
        r = dict(text=line, cites=cites, ok=True, why="", quote="")
        if not re.search(r"[A-Za-z]{2}", body): continue          # a stray citation or arrow on its own line
        if body.endswith(":") and not cites: out.append(r | {"heading": True}); continue
        valid = [c for c in cites if c in contexts]
        if not valid: r.update(ok=False, why="no source cited")
        else:
            share, quote, src = max((best_window(body, contexts[c]) + (c,) for c in valid), key=lambda x: x[0]); joined = " ".join(contexts[c] for c in valid)
            r.update(quote=quote[:400], quote_source=src, match=round(share, 2)); odd = numbers(body) - numbers(joined)
            if odd: r.update(ok=False, why="number not in source: " + ", ".join(sorted(odd)))
            elif share < need: r.update(ok=False, why="source does not say this")
            elif len(extra := new_words(body, joined, q)) > (1 if len(stems(body)) >= 8 else 0): r.update(ok=False, why="adds words the source doesn't use: " + ", ".join(sorted(extra)))
            elif swapped_name(body, joined, q): r.update(ok=False, why="source is about something else")
            elif contradicts(body, joined): r.update(ok=False, why="source warns against this")
            elif NEG.search(body) and not any(NEG.search(w) for w in (lambda ss: [" ".join(ss[i:i + 2]) for i in range(len(ss))])(sentences(joined)) if len(stems(body) & stems(w)) >= 0.5 * len(stems(body))):
                r.update(ok=False, why="the cited source says the opposite")
            elif any(contradicts(body, contexts[c]) for c in contexts if c not in valid): r.update(ok=False, why="another source on the drive warns against this")
        out.append(r)
    seen = set()
    for r in out:                     # the same sentence from two copies of one manual is shown once
        k = " ".join(sorted(stems(CITE.sub("", r["text"]))))
        if r["ok"] and not r.get("heading") and k in seen: r.update(ok=False, why="repeat", repeat=True)
        seen.add(k)
    while out and out[-1].get("heading"): out.pop()
    return out
