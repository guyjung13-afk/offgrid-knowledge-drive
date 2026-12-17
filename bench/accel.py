"""Try a model on the graphics chip (Vulkan). Bonus path only: accel.py <gguf> [gpu layers]"""
import json, os, subprocess, sys, time, urllib.request
from pathlib import Path
R = Path(__file__).resolve().parent.parent; L = R / "staging/tools/ollama-0.40.23/lib/ollama"; log = open(R / "accel.log", "wb")
ngl = sys.argv[2] if len(sys.argv) > 2 else "99"; env = dict(os.environ); 
if ngl != "0": env["GGML_BACKEND_PATH"] = str(L / "vulkan/ggml-vulkan.dll")
t = time.time(); p = subprocess.Popen([L / "llama-server.exe", "-m", sys.argv[1], "-ngl", ngl, "-t", "4", "-c", "6144", "-np", "1", "--host", "127.0.0.1", "--port", "8472", "--offline", "--no-webui"], stdout=log, stderr=log, env=env)
try:
    while True:
        if p.poll() is not None or time.time() - t > 240: sys.exit("engine did not start, see accel.log")
        try: urllib.request.urlopen("http://127.0.0.1:8472/health", timeout=1); break
        except OSError: time.sleep(0.3)
    print("loaded", round(time.time() - t, 1), "s", flush=True)
    for i in range(3):
        b = {"messages": [{"role": "user", "content": f"Run {i}. " + "Apply direct pressure to the wound with a clean dressing and keep the limb raised. " * 60 + "Write 120 words on treating a bleeding wound."}], "max_tokens": 160, "temperature": 0.1, "cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}}
        d = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8472/v1/chat/completions", json.dumps(b).encode(), {"Content-Type": "application/json"}), timeout=300)); t2 = d["timings"]
        print(f"prompt {t2['prompt_n']} tok at {t2['prompt_per_second']:.1f}/s, first word {t2['prompt_ms']/1000:.1f}s, writing {t2['predicted_per_second']:.1f}/s |", d["choices"][0]["message"]["content"][:110].replace("\n", " "), flush=True)
finally: p.kill()
