"""Build index/cards.json: one-tap emergency cards made of the manuals' own words. No AI involved.

Each card names the exact manual sections it quotes. The text is copied, not rewritten, and every block links to its page.
"""
import json, re, sqlite3, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; FULL = ROOT / "staging/index/full.sqlite"
ATP, SURV = "ATP 4-02.11", "FM 3-05.70"
CARDS = [  # title, [(manual title starts with, section starts with, page)]. Consecutive parts from one manual print as one block.
 ("CPR (no pulse, not breathing)", [(ATP, "EXTERNAL CHEST COMPRESSIONS", 94)]),
 ("Heavy bleeding", [(SURV, "CONTROL BLEEDING", 40), (ATP, "APPLICATION OF TOURNIQUETS", 62)]),
 ("Choking", [(ATP, "OPENING THE OBSTRUCTED AIRWAY – CONSCIOUS CASUALTY", 80), (ATP, "Airway Control", 81), (ATP, "Apply Abdominal Thrusts", 81), (ATP, "Apply Chest Thrusts", 82), (ATP, "Airway Control", 83)]),
 ("Burns", [(ATP, "TIER 1 SKILLS FOR THE TREATMENT OF BURNS", 131), (ATP, "Do not touch the casualty", 131), (ATP, "Do not submerge a chemical burn", 132), (ATP, "EXPEDIENT SKILLS USED FOR THE TREATMENT OF BURNS", 132)]),
 ("Shock", [(ATP, "INDICATORS OF SHOCK", 97), (ATP, "POSITION THE CASUALTY FOR SHOCK", 99)]),
 ("Heat stroke", [(ATP, "HEAT STROKE", 189)]),
 ("Hypothermia", [(ATP, "FIRST AID FOR HYPOTHERMIA", 104)]),
 ("Snakebite", [(ATP, "FIRST AID FOR A SNAKEBITE", 179)]),
 ("Broken arm or leg", [(ATP, "PROCEDURES FOR SPLINTING SUSPECTED FRACTURE", 138), (ATP, "SPLINTING ARM FRACTURES", 138), (ATP, "SPLINTING LEG FRACTURES", 137)]),
 ("Make water safe", [("Emergency Disinfection of Drinking Water", "ONLY USE WATER", 1)]),
 ("Generator and carbon monoxide", [("What to Know About Portable Generators", "USCPSC", 2), ("What to Know About Portable Generators", "DON", 2)]),
 ("Shelter: debris hut", [(SURV, "DEBRIS HUT", 82)]),
 ("Signal for rescue", [(SURV, "Mirrors or Shiny Objects", 322), (SURV, "CODES AND SIGNALS", 328)]),
]
def tidy(t):
    t = re.sub(r"(?m)^\s*(\d{1,2}-\d{1,3}\.)\s*", "", t)                   # paragraph numbers like 16-40.
    t = re.sub(r"\s*\n\s*(?=[a-z(,;])", " ", t)                           # rejoin lines broken mid-sentence
    return re.sub(r"[ \t]+", " ", t).strip()
def build():
    db = sqlite3.connect(f"file:{FULL.as_posix()}?mode=ro", uri=True); out = []
    for title, parts in CARDS:
        blocks = []
        for manual, section, page in parts:
            rows = db.execute("""SELECT d.title, d.path, c.page, t.section, t.body FROM chunks c JOIN txt t ON t.id=c.id JOIN docs d ON d.id=c.doc
                WHERE d.kind='pdf' AND d.title LIKE ? AND t.section LIKE ? AND c.page = ? ORDER BY c.id""", (manual + "%", section + "%", page)).fetchall()
            if not rows: sys.exit(f"card {title!r}: no section {section!r} near page {page} in {manual}")
            text = "\n".join(r[4] for r in rows if re.sub(r" \(part.*", "", r[3]) == re.sub(r" \(part.*", "", rows[0][3]))
            head = rows[0][3]
            if not head.isupper() and len(head) > 30: text = head + " " + text      # a warning sentence printed in bold reads as a heading
            if blocks and blocks[-1]["source"] == rows[0][0]: blocks[-1]["text"] += "\n" + tidy(text); continue
            blocks.append(dict(source=rows[0][0], page=rows[0][2], link=f"/library/{rows[0][1]}#page={rows[0][2]}", text=tidy(text)))
        out.append(dict(title=title, blocks=blocks))
    (ROOT / "staging/index/cards.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    for c in out: print(f"{c['title']}: " + "; ".join(f"{b['source'][:22]} p{b['page']} {len(b['text'])} chars" for b in c["blocks"]))
if __name__ == "__main__": build()
