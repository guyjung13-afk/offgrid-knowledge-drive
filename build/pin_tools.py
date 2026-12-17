"""Write build/sources-tools.json: every program and web asset, pinned by version and sha256."""
import json
from pathlib import Path
from fetch import STAGING, sha256
T = [("ollama-engine","llama.cpp server, signed build shipped by Ollama 0.40.23","Ollama Inc. / ggml-org","MIT","https://github.com/ollama/ollama/releases/download/v0.40.23/ollama-windows-amd64.zip","ollama-windows-amd64.zip"),
 ("python","Python 3.14.11 embeddable runtime","Python Software Foundation","PSF-2.0","https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip","python-3.14.11-embed-amd64.zip"),
 ("kiwix-tools","kiwix-serve 3.8.1","Association Kiwix","GPL-3.0-or-later","https://download.kiwix.org/release/kiwix-tools/kiwix-tools_win-x86_64-3.8.1.zip","kiwix-tools_win-x86_64-3.8.1.zip"),
 ("go-pmtiles","pmtiles 1.31.2 (build only, not on the drive)","Protomaps","BSD-3-Clause","https://github.com/protomaps/go-pmtiles/releases/download/v1.31.2/go-pmtiles_1.31.2_Windows_x86_64.zip","go-pmtiles_1.31.2_Windows_x86_64.zip"),
 ("maplibre-gl","MapLibre GL JS 6.22.0","MapLibre","BSD-3-Clause","https://registry.npmjs.org/maplibre-gl/-/maplibre-gl-6.22.0.tgz","web/maplibre-gl-6.22.0.tgz"),
 ("pmtiles-js","PMTiles JS 4.5.0","Protomaps","BSD-3-Clause","https://registry.npmjs.org/pmtiles/-/pmtiles-4.5.0.tgz","web/pmtiles-4.5.0.tgz"),
 ("basemaps-js","Protomaps basemap style 5.7.2","Protomaps","BSD-3-Clause","https://registry.npmjs.org/@protomaps/basemaps/-/basemaps-5.7.2.tgz","web/protomaps-basemaps-5.7.2.tgz"),
 ("basemaps-assets","Noto Sans map fonts and map icons","Noto Project / Protomaps","OFL-1.1 (fonts), BSD-3-Clause (icons)","https://codeload.github.com/protomaps/basemaps-assets/tar.gz/028c18f713baecad011301ff7a69acc39bcc2ae7","web/assets.tgz")]
out = []
for id, title, pub, lic, url, f in T:
    p = STAGING / "tools" / f
    out.append(dict(id=id, category="software", title=title, dest="tools/" + f, publisher=pub, source=url, license=lic, url=url, size=p.stat().st_size, sha256=sha256(p)))
Path(__file__).with_name("sources-tools.json").write_text(json.dumps(out, indent=1), encoding="utf-8"); print(len(out), "tools pinned")
