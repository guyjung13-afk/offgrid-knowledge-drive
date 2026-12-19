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

## Answer check, round 1 (2026-12-17)
Qwen3-8B and Qwen3-14B answered 32 questions on the graphics chip. Automatic citation checks passed 28 and 27 of them. Reading the answers
against the cited pages found that check too kind: several answers cited a real page about the wrong thing.
- Rattlesnake bite: search supplied an insect-bite page. Green beans: the spinach table. Raw elderberries: the source allows only raw petals.
- North by shadow: the passage ended before step 4 and both models made up the ending.
- Both models refused all four questions with no source.

Changes after round 1: passages carry on to the end of the procedure, passages are scored on how many of the question's own words they contain,
the 2026 Army first-aid manual outranks the 2002 one, everyday names map to manual names (green beans: snap beans), the prompt tells the
model to reject sources about a different subject, and any number in an answer that is missing from the sources raises a warning on screen.
Twelve questions were added after these changes were written, so they test the changes rather than shape them.

## Acceptance run from the stick (2026-12-18)
11 of 11 automated checks passed (`bench/results/acceptance-20261218-1154.md`), with internet still connected. Not yet done: a run in airplane mode after a restart, which is the real test of whether Windows lets the unsigned kiwix-serve start offline.
Fixed along the way: the first run failed test 1 because the model and the library read the stick at the same time (library 91 s). The model now loads after the library is up and the search index has been read once.
Known content issue: the 1992 and 2002 Army survival manuals say to cool burns "with ice or water". Current first-aid advice is water, not ice. The assistant reports what its source says, so this needs a content decision.

## Second pass (2026-12-18)
- Emergency tab: 13 cards copied word for word from the manuals (`build/cards.py`), with page links. Read-aloud uses Windows' own offline voices.
- Voice input: Qwen3-ASR 1.7B (Apache 2.0) on the signed engine. Voxtral Mini 3B was tried first and dropped: with this engine's chat template it answered spoken questions instead of writing them down.
- Reranker: bge-reranker-v2-m3 (Apache 2.0) re-orders the top 24 passages before the model sees them.
- Library: Stack Exchange DIY, Electrical Engineering and Gardening (CC BY-SA). Two personal-use packs are on the drive and listed in its own MANIFEST, but kept out of this repo by the owner's choice.
- First aid prefers ATP 4-02.11 (2026) over the 1992 and 2002 manuals, which still say to cool burns with ice.
- Answer check now also drops a line when any source on the drive warns against it, or when a "do not" line has no matching warning in its source.
- Feedback: "Was this useful?" notes are saved on the drive; `bench/feedback.py` turns the misses into test questions.
- Acceptance from the stick: 11 of 11 (`bench/results/acceptance-20261218-1842.md`), internet connected. The airplane-mode run after a restart is still to be done by the owner.
- Known weak answers: allergic reaction (picked a transfusion-reaction page), laptop screen (repair-guide filler), second-degree burn (most lines removed by the check).

## Sweep (2026-12-18, evening)
- The flash drive used for testing disconnected by itself five times under reading load, at full and at gentle speed, and came back as an empty generic device. Treated as failing hardware. The copy step now waits out dropouts and counts them.
- Faults found and fixed: official manuals were being crowded out of search results by the much larger Q&A packs (manuals now come first when they cover the question); engines that stopped were not restarted (a supervisor now restarts them); launcher files had Unix line endings; a malformed feedback note dropped the connection; the acceptance script crashed when the drive was missing.
- After the fixes: 33 unit tests pass, 11 of 11 acceptance checks pass against the build folder, and a 26-question re-run answered every safety question from an official manual.
- Still open: manuals can take the top slots on home-repair questions where they add nothing; the airplane-mode run after a restart.
