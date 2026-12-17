# Off-Grid Knowledge Drive

Builds a USB drive that turns a Windows laptop into an offline emergency reference: a medical encyclopedia, public-domain survival, first-aid
and canning manuals, Texas street maps, and a local AI model that answers from those sources and cites them. No internet, install or admin rights.

**Status: work in progress.** A draft runs from an internal disk. The model choice, the copy to the drive and the airplane-mode tests are not done.

## Build
Needs Windows, Python 3.13, curl, and about 80 GB free. Every download is pinned by size and sha256.

    python -m venv .venv
    .venv/Scripts/python -m pip install libzim==4.1.0 pypdf==7.4.1
    python build/fetch.py build/sources-tools.json
    python build/fetch.py build/sources-models.json bge-small qwen3-8b
    python build/fetch.py build/sources-zim.json wikimed wikivoyage
    python build/fetch.py build/sources-manuals.json

Unpack the Ollama archive to `staging/tools/ollama-0.40.23`, cut the two maps listed in `build/sources-maps.json` with `pmtiles extract`, then:

    .venv/Scripts/python build/index.py text
    .venv/Scripts/python build/index.py select
    .venv/Scripts/python build/index.py vectors --gpu
    python build/assemble.py --model qwen3-8b --to E:\

`assemble.py` never formats a drive and never deletes files it did not put there.

## Test
    .venv/Scripts/python -m unittest discover -s tests

## Known limits
- The unpacking and map cuts above are still manual steps.
- Protomaps keeps daily map builds for about a week, so the map source address expires.
- The assistant can be wrong. Open the cited source before acting on a dose, a canning time or a plant.

## Sources and licenses
`MANIFEST.csv` lists every item with its publisher, address, license, size and hash. Map data (c) OpenStreetMap contributors, ODbL.
What was reused from other projects is in `docs/BUILD_LOG.md`.
