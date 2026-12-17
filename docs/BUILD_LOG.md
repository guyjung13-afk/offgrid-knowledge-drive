# Build log

Target: one Windows 11 x64 laptop, CPU first, and a 64 GB class USB flash drive formatted exFAT (FAT32 can't hold files over 4 GB).

## Versions
See `build/sources-tools.json`. All pinned by version and sha256.

## Choices that differ from the original plan
1. **llama.cpp build.** The ggml-org Windows build (b13418) is unsigned, and Windows Smart App Control can refuse
   unsigned programs. The fix is to ship signed ones, not to weaken the setting. The drive uses the llama.cpp server that Ollama ships: same engine, MIT,
   every file signed by Ollama Inc. Ollama itself is not on the drive.
2. **No third-party Python packages on the drive.** numpy is unsigned, so retrieval uses only the signed Python runtime (SQLite FTS5 plus
   1-bit vectors compared in plain Python).
3. **kiwix-serve is unsigned.** It runs with internet available. Smart App Control can ask a cloud service about unsigned files, so it
   must be proven in airplane mode after a restart before it counts as working.
4. **Post-disaster ZIM left out.** It was planned, but the content rule bans commercial books. Its 108 files include the SAS
   Survival Handbook (file name points to a piracy site), the SAS Self-Defense Handbook and three Foxfire books. No license is stated for
   any file. Inspected, then left out.
5. **Two map files, not one.** `region-z10` (zoom 0-10) and `texas-z15`. The viewer switches at zoom 10.

## Not obtained
- CDC water-safety PDF: cdc.gov refused the automated download (403). EPA's emergency disinfection guide covers the subject.
- Ready.gov hurricane, flood and extreme-heat sheets: the addresses tried are dead. `Are You Ready?` covers all three.
- University extension guides: copyrighted by their universities with mixed terms, so out under the content rule.
- "Official US Army Illustrated Guide to Edible Wild Plants" on archive.org: a commercial edition's scan, unclear terms, out.
- Llama 3.1 8B and Gemma 3 12B: licenses carry use restrictions beyond attribution. Not downloaded.

## Reuse: what was taken from each project
| Project | Taken |
|---|---|
| kiwix/kiwix-tools | kiwix-serve 3.8.1, unmodified |
| johnpsasser/lifeboat (MIT) | Retrieval pattern: FTS5 + 1-bit vectors, everyday-word expansion, two passages per page limit, numbered sources in the prompt |
| elhajahmadj/offline-emergency-library | Archive.org identifiers for the Army manuals |
| Immortal-Protocols/lastbook | Looked at the topic list only; no content taken |
| abrignoni/GLEAPP-MapDownloader | Bounding-box and max-zoom cutting pattern; attribution rule |
| Protomaps PMTiles, basemaps, assets | Map data, viewer protocol, style, fonts, icons |
| rodrigocava/offline-survival-thumbdrive (MIT) | Lessons file: USB load times, kiwix has no CORS headers, thinking switched off per request |
| pcannon67/AI-Survival-USB, gabrielursan-beep/red-alert-llm | Skimmed launchers; nothing taken |
| iiab/iiab | Not studied in depth: Pi server target |

## Map cuts
`pmtiles extract https://build.protomaps.com/20261216.pmtiles <out> --bbox=<box> --maxzoom=<z>`
| File | Box | Max zoom | Size |
|---|---|---|---|
| region-z10.pmtiles | -109.06,24.5,-88.8,37.01 | 10 | 37.5 MB |
| texas-z15.pmtiles | -106.65,25.83,-93.50,36.51 | 15 | 1,482.5 MB |

## Library index (2026-12-17)
- Extracted 72,418 medical articles, 35,007 travel articles and 68 manuals (1.2 million passages).
- Shipped index keeps 316,030 passages (368 MB): manuals in full, article openings, treatment/cause/safety sections, and full travel articles
  for Texas and its neighbors. Everything else is still readable and searchable through kiwix-serve.
- Why trimmed: with every passage in one table, a query plus other work took seconds even from the internal disk, and the stick is far slower.
  After the split, the 32 bench questions each took 0.01 to 0.22 s from the internal disk.
- FM 21-76: the first copy fetched had a seller's banner on every page. Replaced with the Marine Corps edition (MCRP 3-02F, same manual).
