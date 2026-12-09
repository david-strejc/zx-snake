"""c=1 latency bench against an OpenAI-compatible endpoint: decode tok/s and cold prefill."""
import json, os, sys, time, urllib.request

URL = sys.argv[1].rstrip("/") + "/chat/completions"
MODEL = sys.argv[2]
KEY = os.environ.get("LLM_API_KEY", "x")
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 20}


def stream(messages, max_tokens, extra=None):
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True}, **SAMPLING, **(extra or {})}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
    t0 = time.perf_counter(); first = None; usage = None
    with urllib.request.urlopen(req, timeout=900) as r:
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:") or line == b"data: [DONE]":
                continue
            ev = json.loads(line[5:])
            if ev.get("usage"):
                usage = ev["usage"]
            for ch in ev.get("choices", []):
                d = ch.get("delta", {})
                if first is None and (d.get("content") or d.get("reasoning_content") or d.get("reasoning")):
                    first = time.perf_counter()
    t1 = time.perf_counter()
    return t0, first or t1, t1, usage or {}


def decode(name, prompt, n):
    for i in range(2):
        t0, tf, t1, u = stream([{"role": "user", "content": prompt}], n)
    toks = u.get("completion_tokens", 0)
    print(f"{name:10s} ttft={tf - t0:6.3f}s  out={toks:5d}  decode={toks / max(t1 - tf, 1e-9):7.1f} tok/s")


decode("code", "Write a complete, well-tested Python module implementing an LRU cache with per-key TTL, "
       "thread safety and a decorator API. Include pytest tests.", 2000)
decode("prose", "Write a long, detailed essay about the history of the Czech railway network.", 1500)
src = open(sys.argv[3]).read()
for target in (30000, 120000):
    text = (src * (target // max(len(src) // 4, 1) + 1))[: target * 4]
    nonce = str(time.time_ns())  # defeat the prefix cache: cold prefill
    t0, tf, t1, u = stream([{"role": "user", "content": nonce + "\n" + text + "\nSummarise in one word."}], 1)
    p = u.get("prompt_tokens", 0)
    print(f"prefill    prompt={p:6d}  ttft={tf - t0:6.2f}s  = {p / (tf - t0):8.0f} tok/s")
