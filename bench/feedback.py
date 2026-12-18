"""Pull answer feedback off the drive and add the questions marked wrong to the test set.

  python bench/feedback.py E:\\     prints a summary and appends new "bad" questions to bench/questions.json (set "feedback")
Every later bench run then re-asks them, so a fix to the search rules is measured against real misses, and old fixes can't quietly break.
"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; src = Path(sys.argv[1] if len(sys.argv) > 1 else "E:\\") / "index/feedback.jsonl"
rows = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()] if src.exists() else []
qs = json.loads((ROOT / "bench/questions.json").read_text(encoding="utf-8")); known = {q["q"].strip().lower() for q in qs}
bad = [r for r in rows if r["verdict"] == "bad"]; new = []
for r in bad:
    if r["q"].strip().lower() not in known:
        new.append({"id": f"f{len(qs) + len(new) + 1}", "cat": "feedback", "set": "feedback", "q": r["q"].strip(), "note": r.get("note", ""), "answer_given": r["answer"][:500]}); known.add(r["q"].strip().lower())
(ROOT / "bench/questions.json").write_text(json.dumps(qs + new, indent=1, ensure_ascii=False), encoding="utf-8")
print(f"{len(rows)} notes: {len(rows) - len(bad)} useful, {len(bad)} wrong or missing. {len(new)} new questions added to the test set.")
for r in bad: print(" -", r["q"][:90])
