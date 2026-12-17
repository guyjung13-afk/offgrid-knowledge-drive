"""Ask the running station to stop, then confirm its ports are free."""
import json, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from server import PORT, already_running, base, port_busy
if not already_running(): print("It was not running."); sys.exit(0)
urllib.request.urlopen(urllib.request.Request(base(PORT["ui"]) + "/api/stop", b"{}", {"Content-Type": "application/json"}), timeout=10).read()
for _ in range(60):
    if not any(port_busy(p) for p in PORT.values()): print("Stopped. It is safe to remove the drive."); sys.exit(0)
    time.sleep(0.5)
print("Something is still closing. Wait a minute, then try STOP again."); sys.exit(1)
