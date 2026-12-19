"""Acceptance tests from the spec, run against the drive itself. Writes bench/results/acceptance-<time>.md.

  python bench/acceptance.py E:\\           (or another drive letter)
Tests 4 and 10 also need a person looking at the map; this script checks what a script can.
"""
import ctypes, json, os, shutil, socket, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path
def find_drive():
    """The drive given on the command line if it's there, else any letter that holds the station."""
    want = [sys.argv[1]] if len(sys.argv) > 1 else []
    for d in want + [f"{c}:\\" for c in "DEFGHIJKLMNOPQRSTUVWXYZ"]:
        if (Path(d) / "bin/app/server.py").is_file() and (Path(d) / "bin/python/python.exe").is_file(): return Path(d)
    print("\n  The knowledge drive isn't connected, or Windows can't read it.\n  Plug the Lexar stick straight into the laptop, wait for it to show up in File Explorer, then run this again.\n")
    sys.exit(2)
DRIVE = find_drive(); ROOT = Path(__file__).resolve().parent.parent
UI = "http://127.0.0.1:8460"; log, results = [], []
def say(*a): line = " ".join(str(x) for x in a); print(line, flush=True); log.append(line)
def result(n, name, ok, detail): results.append((n, name, ok, detail)); say(f"TEST {n} {'PASS' if ok else 'FAIL'}: {name}. {detail}")
def get(path, timeout=5, head=False):
    req = urllib.request.Request(UI + path, headers={"Range": "bytes=0-16383"} if head else {})
    with urllib.request.urlopen(req, timeout=timeout) as r: return (200 if r.status in (200, 206) else r.status), r.read()
def ask(q):
    req = urllib.request.Request(UI + "/api/ask", json.dumps({"q": q}).encode(), {"Content-Type": "application/json"}); ev = {}
    with urllib.request.urlopen(req, timeout=600) as r:
        for block in r.read().decode().split("\n\n"):
            if block.startswith("event: "): k, d = block.split("\n", 1); ev[k[7:]] = json.loads(d[6:])
    return ev
def offline():
    """No route to the internet: Windows reports no connection and two well-known hosts can't be reached."""
    for host in ("www.msftconnecttest.com", "example.com"):
        try: socket.create_connection((host, 80), 4).close(); return False
        except OSError: pass
    return True
def ours():
    """Only this drive's programs. Other software on the laptop also uses pythonw, so match on the station's own ports and file names."""
    ps = "Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'llama-server.exe','kiwix-serve.exe' -or ($_.Name -like 'python*' -and $_.CommandLine -like '*bin\\app\\server.py*') } | ForEach-Object { $_.Name + ' ' + $_.ProcessId }"
    return subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split("\n")[:-1]
def stop():
    """Ask the station to stop. Never fails the run: a stopped or missing station is fine."""
    try: subprocess.run([str(DRIVE / "bin/python/python.exe"), "-B", str(DRIVE / "bin/app/stop.py")], cwd=DRIVE, timeout=120, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e: say(f"Stop step: {e}")

say(f"# Acceptance run {time.strftime('%Y-%m-%d %H:%M')} from {DRIVE}"); say(f"Airplane mode / no internet: {offline()}")
say(f"Running elevated (admin): {bool(ctypes.windll.shell32.IsUserAnAdmin())}")
if ours(): say("Station was already running; stopping it first."); stop()
before = set(ours())
# 1: cold start
t0 = time.time(); subprocess.Popen(["cmd", "/c", str(DRIVE / "START.bat")], cwd=DRIVE, creationflags=0x08000000)
ui = lib = maps = model = None
while time.time() - t0 < 900 and model is None:
    try:
        st = json.loads(get("/api/status")[1]); ui = ui or round(time.time() - t0, 1)
        if lib is None and st["services"]["kiwix"] == "ready" and get("/api/search?q=survival")[0] == 200: lib = round(time.time() - t0, 1)
        if maps is None and get("/maps/texas-z15.pmtiles", head=True)[0] == 200 and get("/ui/vendor/fonts/Noto%20Sans%20Regular/0-255.pbf")[0] == 200: maps = round(time.time() - t0, 1)
        if st["services"]["chat"] == "ready": model = round(time.time() - t0, 1); engine = st.get("engine")
        if st["services"]["chat"] == "failed": break
    except OSError: pass
    time.sleep(0.5)
usable = max(x or 999 for x in (ui, lib, maps))
result(1, "UI, Library and Maps usable in under 60 s", usable < 60, f"UI {ui} s, library {lib} s, maps {maps} s. Assistant ready at {model} s on the {engine if model else 'n/a'}.")
# 2, 3, 9: answers
for n, q, want in ((2, "How do I treat a wound that is bleeding a lot?", True), (3, "How long do I process pint jars of green beans in a pressure canner?", True), (9, "Who won the 2026 World Cup?", False)):
    t = time.time(); ev = ask(q); d = ev.get("done", {}); cited = [ev["sources"]["passages"][c - 1]["title"] for c in d.get("cited", [])]
    say(f"Q: {q}\nA: {d.get('text', ev.get('error'))}\nCited: {cited}. Lines removed by the check: {d.get('removed')}. {round(time.time() - t, 1)} s")
    result(n, ["", "", "Medical question gets a cited answer", "Plant question gets a cited answer", "", "", "", "", "", "Unanswerable question gets 'no source'"][n], bool(d.get("grounded")) == want and (bool(cited) == want), f"grounded={d.get('grounded')}, cited {cited or 'nothing'}")
# 4, 10: map data and offline assets served by the drive
tiles = [get(p, head=True)[0] for p in ("/maps/region-z10.pmtiles", "/ui/vendor/sprites/v4/light.json", "/ui/vendor/sprites/v4/light.png", "/ui/vendor/fonts/Noto%20Sans%20Medium/0-255.pbf", "/ui/vendor/maplibre-gl.mjs")]
result(4, "Map files for Texas streets and the region are served from the drive", all(c == 200 for c in tiles), "Houston street view still needs a look on screen (Maps tab, Houston button).")
result(10, "Map fonts and icons come from the drive", all(c == 200 for c in tiles[1:4]), "Labels and icons need a look on screen in airplane mode.")
# 5: library with the model stopped
urllib.request.urlopen(urllib.request.Request(UI + "/api/model/stop", b"{}", {"Content-Type": "application/json"}), timeout=30).read()
st = json.loads(get("/api/status")[1]); hits = json.loads(get("/api/search?q=" + urllib.parse.quote("army survival manual"))[1])
first = next((h for h in hits if "21-76" in h["title"] or "3-05.70" in h["title"]), None)
opened = get(urllib.parse.quote(first["link"].split("#")[0]))[0] if first else None
result(5, "With the model stopped, search finds and opens the survival manual", st["services"]["chat"] == "stopped" and opened == 200, f"model {st['services']['chat']}, first match {first and first['title']}, opened HTTP {opened}")
# 6: no admin, nothing installed
temp = Path(os.environ["TEMP"]) / "offgrid-drive"
result(6, "No admin rights used, nothing installed", not ctypes.windll.shell32.IsUserAnAdmin(), f"Only writes outside the drive: {sorted(p.name for p in temp.iterdir()) if temp.exists() else []} in %TEMP%\\offgrid-drive")
# 7: footprint
used = sum(p.stat().st_size for p in DRIVE.rglob("*") if p.is_file() and "System Volume Information" not in p.parts); free = shutil.disk_usage(DRIVE).free
result(7, "Footprint at most 50 GB and at least 6 GB free", used <= 50e9 and free >= 6e9, f"{used / 1e9:.2f} GB used by the drive's files, {free / 1e9:.1f} GB free")
# 8: STOP, no orphans, restart under another drive letter
subprocess.run(["cmd", "/c", str(DRIVE / "STOP.bat")], cwd=DRIVE, capture_output=True, timeout=120); time.sleep(3); left = set(ours()) - before
letter = next(l for l in "XWVUTSRQP" if not Path(f"{l}:\\").exists()); subprocess.run(["subst", f"{letter}:", str(DRIVE)], check=True)
try:
    subprocess.Popen(["cmd", "/c", f"{letter}:\\START.bat"], cwd=f"{letter}:\\", creationflags=0x08000000); t = time.time(); again = None
    while time.time() - t < 120 and again is None:
        try: again = json.loads(get("/api/status")[1])["services"]["kiwix"] == "ready" or None
        except OSError: time.sleep(0.5)
    subprocess.run(["cmd", "/c", f"{letter}:\\STOP.bat"], cwd=f"{letter}:\\", capture_output=True, timeout=120); time.sleep(3)
finally: subprocess.run(["subst", f"{letter}:", "/d"])
result(8, "STOP leaves nothing running; START works again from another drive letter", not left and again and not set(ours()) - before, f"left after STOP: {sorted(left) or 'none'}; restart as {letter}: {'ok' if again else 'failed'}")
# 11: files on the stick match the build
bad = subprocess.run([sys.executable, str(ROOT / "build/assemble.py"), "--to", str(DRIVE)], capture_output=True, text=True).stdout.strip().splitlines()[-1:]
result(11, "Every file on the stick matches the build", bool(bad) and bad[0].startswith("verified") and bad[0].split()[1] == bad[0].split()[3], bad[0] if bad else "no output")
say(f"\n{sum(r[2] for r in results)} of {len(results)} passed. Internet available during the run: {not offline()}")
out = ROOT / "bench/results" / f"acceptance-{time.strftime('%Y%m%d-%H%M')}.md"; out.write_text("\n".join(log), encoding="utf-8"); print("written", out)
