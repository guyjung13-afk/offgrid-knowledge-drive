"""Turn a PDF manual into whole, titled sections: [(heading path, first page, text)].

Headings come from the page's own typography (bold or larger lines). Running headers, footers and page numbers are dropped.
USDA canning tables are rewritten as plain sentences, because a raw table loses which food and jar size a time belongs to.
"""
import collections, logging, re
from pypdf import PdfReader
logging.getLogger("pypdf").setLevel(logging.ERROR)
UNIT = 2600   # longest section kept in one piece
NOT_HEADING = re.compile(r"^(do not|not|note|notes|warning|caution|danger|quantity|quality|procedure|yield|figure|table|step)\b[ :.\d-]*$|^[\W\d]+$|^(figure|table) \d", re.I)

def clean(t):
    t = t.replace("\xa0", " ").replace("�", " ").replace("­", "")
    return re.sub(r"\s+", " ", re.sub(r"\b\d{2,3}B(?=[A-Z])", "", t)).strip()

def squash(t): return re.sub(r"\W+", "", t.replace("�", "")).lower()

def page_lines(page):
    """[(text, is_bold, size)] for each printed line. The plain text gives the lines, the font callbacks say which are headings."""
    runs, szs = [[]], []                      # runs of neighbouring bold text, and text sizes
    def visit(text, cm, tm, font, size):
        sz = round(size * abs(tm[3] or 1) * abs(cm[3] or 1), 1); name = str((font or {}).get("/BaseFont", ""))
        if not text.strip() or sz < 4: return
        szs.append((squash(text), sz))
        if re.search(r"bold|black|heavy", name, re.I): runs[-1].append(squash(text))
        elif re.search(r"\w", text): runs.append([])
    plain = page.extract_text(visitor_text=visit) or ""; bold = ["".join(r) for r in runs if r]; big = {}
    for t, z in szs: big[t] = max(big.get(t, 0), z)
    common = collections.Counter(); [common.update({z: len(t)}) for t, z in szs]; norm = common.most_common(1)[0][0] if common else 10
    out = []
    for raw in plain.split("\n"):
        t = clean(raw); k = squash(t)
        if t: out.append((t, len(k) > 2 and any(k in r for r in bold), big.get(k, norm)))
    return out

ALT = r"(?:0|\d,\d{3})\s*[–-]\s*\d,\d{3}\s*ft|Above\s*\d,\d{3}\s*ft"
def canning_tables(text):
    """Find USDA process-time tables in page text. Returns [(food, sentences)]."""
    t = clean(text); out = []
    heads = list(re.finditer(r"Recommended process time for (.{3,90}?) in an? (dial-gauge pressure canner|weighted-gauge pressure canner|boiling-water canner)", t, re.I))
    for i, h in enumerate(heads):
        body = t[h.end():heads[i + 1].start() if i + 1 < len(heads) else h.end() + 700]
        alts = [re.sub(r"\s*[–-]\s*", "–", re.sub(r"\s+", " ", a)).replace("Above", "above") for a in re.findall(ALT, body)]
        if not alts: continue
        rows = []
        for m in re.finditer(r"(Half-pints or Pints|Half-pints|Pints or Quarts|Pints|Quarts)((?:\s+\d+(?:\s*(?:min|lb))?)+)", body):
            v = re.findall(r"\d+", m[2])
            if "pressure" in h[2] and len(v) >= len(alts) + 1: rows.append(f"{m[1]}: process {v[0]} minutes, at " + ", ".join(f"{p} lb pressure ({a})" for p, a in zip(v[1:], alts)) + ".")
            elif "boiling" in h[2] and len(v) >= len(alts): rows.append(f"{m[1]}: process " + ", ".join(f"{p} minutes ({a})" for p, a in zip(v, alts)) + ".")
        if rows: out.append((h[1], f"In a {h[2]}: " + " ".join(rows)))
    merged = {}
    for food, text in out: merged.setdefault(food.lower(), [food, []])[1].append(text)
    also = lambda f: " (also called green beans, string beans or wax beans)" if f.lower().startswith("snap and") else ""
    return [(food + also(food), f"USDA process times for {food}{also(food)}.\n" + "\n".join(ts)) for food, ts in merged.values()]

def sections(path):
    pages = [page_lines(p) for p in PdfReader(path).pages]
    norm = lambda t: re.sub(r"\d+", "#", t.lower())
    edge = collections.Counter(norm(l[0]) for pg in pages for l in {*pg[:4], *pg[-4:]}); limit = max(4, len(pages) * 0.04)
    sizes = collections.Counter(); [sizes.update({round(l[2]): len(l[0])}) for pg in pages for l in pg]; body = sizes.most_common(1)[0][0] if sizes else 10
    out, head, buf, start, last_head = [], "", [], 1, False
    def flush():
        t = "\n".join(buf).strip(); buf.clear()
        if len(t) > 40: out.append((head, start, re.sub(r"(\w)-\n(?=[a-z])", r"\1", t)))
    for n, pg in enumerate(pages, 1):
        for i, (t, bold, size) in enumerate(pg):
            if (i < 4 or i >= len(pg) - 4) and (edge[norm(t)] >= limit or re.fullmatch(r"[\divx\W]+(-\d+)?", t)): continue
            big = size >= body + 1.5
            if (bold or big) and 3 < len(t) < 90 and not NOT_HEADING.match(t) and not t.endswith((",", ";", ".", "—")) and re.match(r"[A-Z0-9“\"(§•]", t) and not re.match(r"DO NOT|NOT |REMEMBER", t) and re.search(r"[A-Za-z]{3}", t):
                if last_head and not buf: head = f"{head} {t}" if len(head) < 60 else t
                else: flush(); head = t
                start, last_head = n, True; continue
            if not buf: start = n
            buf.append(t); last_head = False
        for food, text in canning_tables("\n".join(l[0] for l in pg)): out.append((f"Canning time: {food}", n, text))
    flush(); return out

def units(path):
    """Sections, with long ones split at line breaks. Each later part repeats the heading and says which part it is."""
    res = []
    for head, page, text in sections(path):
        parts, cur = [], ""
        for line in text.split("\n"):
            if len(cur) + len(line) > UNIT and cur: parts.append(cur); cur = cur[-250:].split("\n", 1)[-1] + "\n" if len(cur) > 250 else ""
            cur += line + "\n"
        parts.append(cur)
        for i, p in enumerate(parts): res.append((head + (f" (part {i + 1} of {len(parts)})" if len(parts) > 1 else ""), p.strip(), page))
    return res
