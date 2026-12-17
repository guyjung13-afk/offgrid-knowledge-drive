"""Pin the Kiwix packs using the sha256 files Kiwix publishes. Writes build/sources-zim.json."""
import json, subprocess
from pathlib import Path
Z = [("wikimed","wikipedia","wikipedia_en_medicine_maxi_2026-10.zim","WikiMed medical encyclopedia","Wikimedia contributors, packaged by Kiwix","CC BY-SA 4.0"),
     ("wikivoyage","wikivoyage","wikivoyage_en_all_maxi_2026-12.zim","Wikivoyage travel guide","Wikimedia contributors, packaged by Kiwix","CC BY-SA 4.0"),
     ("post-disaster","other","zimgit-post-disaster_en_2024-05.zim","Post Disaster Resource Library","openZIM compilation","UNVERIFIED: EXCLUDED, contains commercial books")]
out = []
for id, d, f, title, pub, lic in Z:
    u = f"https://download.kiwix.org/zim/{d}/{f}"
    sha = subprocess.check_output(["curl","-fsSL",u+".sha256"], text=True).split()[0]
    head = subprocess.check_output(["curl","-fsSIL",u], text=True).lower()
    size = int([l for l in head.splitlines() if l.startswith("content-length")][-1].split(":")[1])
    out.append(dict(id=id, category="library", title=title, dest="library/zim/"+f, publisher=pub, source=u, license=lic, url=u, size=size, sha256=sha))
    print(id, size, sha)
Path(__file__).with_name("sources-zim.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
