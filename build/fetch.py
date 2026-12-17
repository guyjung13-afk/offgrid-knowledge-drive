"""Download pinned sources into staging/ and verify size and sha256. Resumable.

Usage: python build/fetch.py <sources.json> [id ...]
A file only gets its final name after its hash matches.
"""
import hashlib, json, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / "staging"

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 22):
            h.update(b)
    return h.hexdigest()

def verify(path, entry):
    if entry.get("size") and os.path.getsize(path) != entry["size"]:
        raise ValueError(f"{entry['id']}: size {os.path.getsize(path)} != {entry['size']}")
    got = sha256(path)
    if entry.get("sha256") and got != entry["sha256"]:
        raise ValueError(f"{entry['id']}: sha256 {got} != {entry['sha256']}")
    return got

def fetch(entry, staging=STAGING):
    out = Path(staging) / entry["dest"]
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        verify(out, entry)
        print("have", entry["id"], flush=True)
        return out
    part = out.with_name(out.name + ".part")
    if not (part.exists() and entry.get("size") and part.stat().st_size == entry["size"]):
        subprocess.run(["curl", "-fL", "--retry", "8", "--retry-all-errors", "-C", "-", "-sS", "-o", str(part), entry["url"]], check=True)
    try:
        got = verify(part, entry)
    except ValueError:
        part.unlink()
        raise
    part.rename(out)
    print("ok", entry["id"], got, flush=True)
    return out

if __name__ == "__main__":
    entries = json.load(open(sys.argv[1], encoding="utf-8"))
    want = set(sys.argv[2:])
    failed = []
    for e in entries:
        if want and e["id"] not in want:
            continue
        try:
            fetch(e)
        except Exception as ex:
            failed.append(e["id"]); print("FAIL", e["id"], ex, flush=True)
    sys.exit(1 if failed else 0)
