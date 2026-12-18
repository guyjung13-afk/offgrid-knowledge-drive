"""Bench chat models with the station's own retrieval, prompt and citation check.

  python bench/bench.py screen <model-id> [--load-from E:/bench]   load time, speed, peak memory
  python bench/bench.py suite  <model-id>                          every question; answers go to bench/results/
Needs an assembled dist/ with vectors. Grounding is judged afterwards by reading each answer against its sources.
"""
import ctypes, json, os, shutil, subprocess, sys, time, urllib.request
from ctypes import wintypes as w
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; os.environ["OFFGRID_ROOT"] = str(ROOT / "dist")
sys.path.insert(0, str(ROOT / "app"))
import server as S
OUT = ROOT / "private/bench-results"; OUT.mkdir(parents=True, exist_ok=True)  # answers can quote personal-use packs, so full results stay out of the repo

class Mem(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in ("peak_ws", "ws", "a", "b", "c", "d", "pagefile", "peak_pagefile")]
def peak_gb(p):
    m = Mem(); m.cb = ctypes.sizeof(m); f = ctypes.WinDLL("psapi").GetProcessMemoryInfo; f.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
    f(int(p._handle), ctypes.byref(m), m.cb); return round(m.peak_ws / 1e9, 2)
def files(mid): return [ROOT / "staging" / m["dest"] for m in json.loads((ROOT / "build/sources-models.json").read_text()) if m["id"] == mid or m["id"].startswith(mid + "-")]

def read_speed(paths):
    """Read files with the Windows cache bypassed, so this is the drive's real speed."""
    k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateFileW.restype = w.HANDLE; k.VirtualAlloc.restype = ctypes.c_void_p; k.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, w.DWORD, w.DWORD]
    k.ReadFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]; k.CloseHandle.argtypes = [w.HANDLE]
    n, buf, got, total, t = 4 << 20, None, w.DWORD(), 0, time.time(); buf = k.VirtualAlloc(None, n, 0x3000, 4)
    for p in paths:
        h = k.CreateFileW(str(p), 0x80000000, 1, None, 3, 0x28000000, None)
        if h in (None, w.HANDLE(-1).value): raise ctypes.WinError(ctypes.get_last_error())
        while k.ReadFile(h, buf, n, ctypes.byref(got), None) and got.value: total += got.value
        k.CloseHandle(h)
    s = time.time() - t; return dict(seconds=round(s, 1), mb_per_s=round(total / 1e6 / s, 1), gb=round(total / 1e9, 2))

def chat(body):
    r = urllib.request.Request(S.base(S.PORT["chat"]) + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + S.KEY})
    with urllib.request.urlopen(r, timeout=1800) as f: return json.load(f)

def station(mid, threads=None):
    fs = files(mid); S.CFG["chat_model"] = str(fs[0])
    if threads: S.CFG["threads"] = threads
    S.CFG["use_graphics_chip"] = "--gpu" in sys.argv; st = S.Station(); st.index.load_vectors(); st.ready["vectors"] = 0
    st.llama("embed", S.CFG["embed_model"], "--embeddings", "-c", 512, "-ub", 512, "-t", 2, "-np", 1); st.watch("embed"); st.start_chat(); t = time.time()
    gpu = S.CFG["use_graphics_chip"]
    st.llama("rerank", S.CFG["rerank_model"], "--reranking", "-c", 8192, "-ub", 8192, "-b", 8192, "-np", 1, "-t", 2, *(["-ngl", 99] if gpu else []), gpu=gpu); st.watch("rerank")
    while not {"chat", "embed", "rerank"} <= st.ready.keys():
        if st.kids["chat"].poll() is not None and st.engine == "processor": sys.exit("chat server exited, see " + str(S.TMP / "chat.log"))
        time.sleep(0.2)
    return st

TAG = "gpu" if "--gpu" in sys.argv else "cpu"
def save(name, d): d["engine"] = TAG; (OUT / f"{name}-{TAG}.json").write_text(json.dumps(d, indent=1), encoding="utf-8"); print(json.dumps({k: v for k, v in d.items() if k != "answers"}))

def screen(mid, folder=None):
    res = dict(model=mid, size_gb=round(sum(f.stat().st_size for f in files(mid)) / 1e9, 2))
    if folder: res["cold_read_from_stick"] = read_speed([Path(folder) / f.name for f in files(mid)])
    passage = " ".join(["Apply direct pressure to the wound with a clean dressing and keep the limb raised."] * 60)
    for th in ((4,) if TAG == "gpu" else (4, 8)):
        st = station(mid, th); runs = []
        for i in range(3):
            d = chat({"messages": [{"role": "user", "content": f"Run {i}. {passage}\nWrite 120 words on treating a bleeding wound."}], "max_tokens": 160, "temperature": 0.1, "cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}})["timings"]; runs.append(d)
        res[f"threads_{th}"] = dict(load_from_internal_s=st.ready["chat"], prompt_tok_s=[round(r["prompt_per_second"], 1) for r in runs], decode_tok_s=[round(r["predicted_per_second"], 1) for r in runs],
                                    ttft_s=[round(r["prompt_ms"] / 1000, 1) for r in runs], prompt_tokens=runs[0]["prompt_n"], peak_ram_gb=peak_gb(st.kids["chat"]))
        if TAG == "gpu" and st.engine != "graphics chip": res["note"] = "did not fit on the graphics chip; ran on the processor"
        st.stopping = True
        for p in list(st.kids.values()): p.kill(); p.wait()
        time.sleep(2)
    save(f"screen-{mid}", res)

def suite(mid, threads=None, only=None):
    st = station(mid, threads); ans = []
    for q in json.loads((ROOT / "bench/questions.json").read_text(encoding="utf-8")):
        if only and q["id"] not in only: continue
        src = done = None
        for ev, d in st.ask(q["q"]):
            if ev == "sources": src = d
            if ev in ("done", "error"): done = d
        ans.append({**q, "sources": src["passages"], "similarity": src["similarity"], **done}); print(q["id"], done.get("grounded"), done.get("cited"), done.get("ttft_s"), flush=True)
    tm = [a["timings"] for a in ans if a.get("timings")]; mean = lambda x: round(sum(x) / len(x), 2) if x else None
    save(f"suite-{mid}", dict(model=mid, peak_ram_gb=peak_gb(st.kids["chat"]), mean_ttft_s=mean([a["ttft_s"] for a in ans if a.get("ttft_s")]), mean_decode_tok_s=mean([t["predicted_per_second"] for t in tm]), answers=ans))
    st.stopping = True
    for p in list(st.kids.values()): p.kill()

if __name__ == "__main__":
    a = sys.argv; opt = lambda n: a[a.index(n) + 1] if n in a else None
    screen(a[2], opt("--load-from")) if a[1] == "screen" else suite(a[2], int(opt("--threads") or 0) or None, opt("--only") and opt("--only").split(","))
