"""Assemble the drive folder from staging/, then optionally copy it to a target and verify every byte.

  python build/assemble.py --model qwen3-8b            builds dist/
  python build/assemble.py --model qwen3-8b --to E:\\   also copies to the stick and re-hashes it there

Never formats and never deletes files it did not put there.
"""
import argparse, csv, datetime, json, os, shutil, sys, tarfile, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from fetch import ROOT, STAGING, sha256, verify
DIST = ROOT / "dist"; LIMIT = 50 * 10**9
def load(n): return json.loads((ROOT / f"build/sources-{n}.json").read_text(encoding="utf-8"))

def link(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists(): dst.unlink()
    try: os.link(src, dst)          # no second copy of multi-GB files on the laptop
    except OSError: shutil.copy2(src, dst)

def build(model):
    if DIST.exists(): shutil.rmtree(DIST)
    tools = {t["id"]: t for t in load("tools")}
    for t in tools.values(): verify(STAGING / t["dest"], t)
    tz = lambda i: STAGING / tools[i]["dest"]
    with zipfile.ZipFile(tz("python")) as z: z.extractall(DIST / "bin/python")
    pth = next((DIST / "bin/python").glob("python*._pth")); pth.write_text(pth.read_text() + "\n../app\n")
    with zipfile.ZipFile(tz("ollama-engine")) as z:
        for n in z.namelist():
            rel = n.removeprefix("lib/ollama/")
            if n.startswith("lib/ollama/") and rel and not rel.endswith("/") and ("/" not in rel or rel.startswith("vulkan/")) and "quantize" not in rel:
                p = DIST / "bin/llama" / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(z.read(n))
    with zipfile.ZipFile(tz("kiwix-tools")) as z:
        for n in z.namelist():
            b = n.rsplit("/", 1)[-1]
            if b and b not in ("kiwix-manage.exe", "kiwix-search.exe"):
                p = DIST / "bin/kiwix" / b; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(z.read(n))
    for f in (ROOT / "app").glob("*.py"): link(f, DIST / "bin/app" / f.name)
    for f in (ROOT / "ui").iterdir(): link(f, DIST / "ui" / f.name)
    V = DIST / "ui/vendor"; V.mkdir(parents=True)
    for i, names in {"maplibre-gl": ["maplibre-gl.mjs", "maplibre-gl-worker.mjs", "maplibre-gl.css"], "pmtiles-js": ["pmtiles.js"], "basemaps-js": ["basemaps.js"]}.items():
        with tarfile.open(tz(i)) as t:
            for n in names: (V / n).write_bytes(t.extractfile(f"package/dist/{n}").read())
    with tarfile.open(tz("basemaps-assets")) as t:
        for m in t.getmembers():
            rel = m.name.split("/", 1)[-1]
            if m.isfile() and rel.startswith(("fonts/", "sprites/v4/")): p = V / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(t.extractfile(m).read())
    extra = ("bge-small", "bge-reranker", "qwen3-asr-1", "qwen3-asr-2")      # search, reranker and voice ride along with the chat model
    models = [m for m in load("models") if m["id"] in extra or m["id"] == model or m["id"].startswith(model + "-")]
    priv = ROOT / "private/sources-private.json"; private = json.loads(priv.read_text(encoding="utf-8")) if priv.exists() else []
    items = [x for x in load("zim") + private + load("manuals") if not x["license"].startswith("UNVERIFIED")] + models
    for x in items: verify(STAGING / x["dest"], x); link(STAGING / x["dest"], DIST / x["dest"])
    for f in (STAGING / "maps").glob("*.pmtiles"): link(f, DIST / "maps" / f.name)
    for n in ("library.sqlite", "vectors.bin", "vector_ids.bin", "shelf.json", "cards.json"):
        if n.startswith("vector") and "--draft" in sys.argv: continue
        link(STAGING / "index" / n, DIST / "index" / n)
    cfg = json.loads((ROOT / "app/config.json").read_text()); cfg["chat_model"] = [m["dest"] for m in models if m["id"] not in extra][0]
    (DIST / "bin/app/config.json").write_text(json.dumps(cfg, indent=1))
    for f in (ROOT / "drive").iterdir():   # Windows line endings always: cmd.exe can lose its place in a batch file without them
        (DIST / f.name).write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    rows = [(x["title"] if "title" in x else x["dest"].split("/")[-1], x["publisher"], x["source"], x["license"], x["size"], x["sha256"], x.get("fetched") or day(STAGING / x["dest"]), x["dest"]) for x in items + [t for t in tools.values() if t["id"] != "go-pmtiles"]]
    m = json.loads((ROOT / "build/sources-maps.json").read_text())
    rows += [(x["title"], "OpenStreetMap contributors, Protomaps", x["source"], "ODbL 1.0. Credit: (c) OpenStreetMap contributors", (STAGING / x["dest"]).stat().st_size, sha256(STAGING / x["dest"]), day(STAGING / x["dest"]), x["dest"]) for x in m]
    with open(DIST / "MANIFEST.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(["name", "publisher", "source_url", "license_terms", "size_bytes", "sha256", "date_fetched", "path_or_package"]); w.writerows(rows)
    with open(ROOT / "MANIFEST.csv", "w", newline="", encoding="utf-8-sig") as f:   # the repo's copy leaves out the personal-use packs
        w = csv.writer(f); w.writerow(["name", "publisher", "source_url", "license_terms", "size_bytes", "sha256", "date_fetched", "path_or_package"])
        w.writerows(r for r in rows if r[7] not in {x["dest"] for x in private})
    total = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file()); print("footprint GB", round(total / 1e9, 2))
    if total > LIMIT: sys.exit("over the 50 GB budget: stop and report")

def day(p): return datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()

DROPS = []
def steady(fn, target, tries=6):
    """Run fn; if the drive drops out mid-read or mid-write, wait for it to come back and try again. Every drop is counted."""
    import time
    for n in range(tries):
        try: return fn()
        except OSError as e:
            DROPS.append(time.strftime("%H:%M:%S")); print(f"  drive dropped out at {DROPS[-1]} ({e.__class__.__name__} {e.errno}); waiting for it to return", flush=True)
            t = time.time()
            def back():
                try: return (Path(target) / "bin").is_dir()
                except OSError: return False
            while time.time() - t < 180 and not back(): time.sleep(3)
            time.sleep(5)
    raise SystemExit(f"the drive dropped out {tries} times on one file: it is not reliable in this port")

def copy(to, skip=()):
    to = Path(to); files = [p for p in DIST.rglob("*") if p.is_file() and p.relative_to(DIST).parts[0] not in skip]
    need = sum(p.stat().st_size for p in files if not (to / p.relative_to(DIST)).exists())
    if shutil.disk_usage(to).free - need < 6 * 10**9: sys.exit("not enough room: would leave under 6 GB free")
    want = {p: sha256(p) for p in files}                      # hash the build once
    def put(p, d):
        d.parent.mkdir(parents=True, exist_ok=True); part = d.with_name(d.name + ".part"); shutil.copyfile(p, part); os.replace(part, d)
    for p in sorted(files, key=lambda p: p.stat().st_size):
        d = to / p.relative_to(DIST)
        if steady(lambda: d.exists() and d.stat().st_size == p.stat().st_size and sha256(d) == want[p], to): continue
        steady(lambda: put(p, d), to); print("copied", d, flush=True)
    bad = [str(p) for p in files if steady(lambda: sha256(to / p.relative_to(DIST)), to) != want[p]]
    print("verified", len(files) - len(bad), "of", len(files), "| drive dropouts during this run:", len(DROPS), DROPS); sys.exit("\n".join(bad) if bad else 0)

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--model"); a.add_argument("--to"); a.add_argument("--skip", default="", help="comma-separated top-level names to leave for later"); a.add_argument("--draft", action="store_true", help="allow a build without vectors, for testing"); a = a.parse_args()
    if a.model: build(a.model)
    if a.to: copy(a.to, a.skip.split(","))
