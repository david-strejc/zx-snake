# Qwen4-35B-A3B on RunPod RTX PRO 6000 — Basalt, for opencode and oh-my-pi

> **Terminated 2026-12-09** after the session (`podTerminate`, volume gone, endpoint 404).
> **2026-12-10 (terminated same day, both pods and volumes gone):** pod `l4r0xj6atgszdo` (replaced `dx1tamul4wv8tf`: podResume failed, "not enough free GPUs on the host") serves the abliterated `nokeepai/Qwen4-35B-A3B-Unbound-Basalt` pack
> (`Qwen4-35B-A3B-Unbound-NVFP4-PLE-Q8_0.basalt`, 47 GB, Unbound v1.2) as `qwen4-35b-a3b-unbound`, env `PACK=UNBOUND`.

Redeploy = `podFindAndDeployOnDemand` (secure cloud, `NVIDIA RTX PRO 6000 Blackwell Server Edition`, $2.69/h), image
`lmsysorg/sglang:qwen4` (only for its CUDA 13 userland and Python), 150 GB volume at `/workspace`, ports `8000/http,22/tcp`,
env `PUBLIC_KEY`, `LLM_API_KEY`, `PACK` (`MXFP8` | `NVFP4` | `UNBOUND`), dockerArgs
`bash -c "echo <base64 tar of boot.sh serve-basalt.sh basalt-*.json> | base64 -d | tar xz --no-same-owner -C /workspace; exec bash /workspace/boot.sh"`.
`boot.sh` builds the volume on first boot (Basalt release, venv, the pack named in `basalt-$PACK.json`; ~3 min) and serves.
Endpoint `https://<POD_ID>-8000.proxy.runpod.net/v1`, Bearer key = pod env `LLM_API_KEY`.

## Measured, c=1, same pod, 600 W (`bench.py`, second of two runs, temp 1.0 / top_p 0.95 / top_k 20)

| engine / weights | code decode | prose decode | cold prefill 28K | cold prefill 113K |
|---|---:|---:|---:|---:|
| SGLang 0.5.24 NVFP4 + DFlash2 (cookbook 2.5, Marlin) | 251 | 228 | 15.5K | 7.7K |
| **Basalt 0.7.2 MXFP8 pack + DFlash2 (running, 8-bit by choice)** | **391** | **335** | **27.8K** | **27.6K** |
| Basalt 0.7.2 NVFP4 pack + DFlash2 (fastest) | 431 | 388 | 37.8K | 37.3K |
| Basalt 0.7.2 **Unbound v1.2** NVFP4 + Q8_0 PLE (2026-12-10, pod `dx1tamul4wv8tf`, ctx 524K, vision on) | 455 | 362 | 38.7K | 36.8K |

Quality per the pack card (KLD vs BF16): NVFP4 0.071 (top-1 93.7 %, code/reasoning >97 %), MXFP8 0.039 (95.4 %).
Runs MXFP8 (8-bit, closer to BF16) since 2026-12-09; `serve-basalt.sh NVFP4` + boot.sh for the fastest. opencode bug-fix task (read, edit, bash, answer): 6.7 s wall.

## oh-my-pi (omp 19.4.10) client, 2026-12-10

`~/.omp/agent/models.yml` provider `runpod-unbound` (key via `apiKey: "!cat ~/.config/runpod-qwen4-unbound.key"`), compat
`thinkingFormat: qwen`, `qwenTemplateReasoningEffort`, `reasoningDisableMode: qwen-template-false`, `replayReasoningContent`,
`qwenPreserveThinking`, `toolSchemaFlavor: grammar`; thinking efforts `low/high/xhigh`. Every role points at it
(`models.offline: true`). Replayed reasoning keeps Basalt's prefix cache: an omp turn reads ~16K with 99.5 % cached, ttft 0.1 s.
Bug-fix task (read, edit, answer): 7.9 s. `omp -p` needs `</dev/null` when stdin is not a TTY (hangs in `readPipedInput`).
Benchmarks through the RunPod proxy get 403 for Python-urllib's User-Agent: run `bench.py` on the pod over 127.0.0.1.

## Build the volume (once)

```bash
cd /workspace/basalt && curl -fsSL https://github.com/jesdga95/basalt/releases/download/v0.7.2/basalt-v0.7.2-linux-x64.tar.gz | tar xz
uv venv -p 3.12 /workspace/basalt/venv && VIRTUAL_ENV=/workspace/basalt/venv uv pip install -r basalt-v0.7.2-linux-x64/requirements.txt
hf download jesdga/Qwen4-35B-A3B-Basalt Qwen4-35B-A3B-MXFP8.basalt Qwen4-35B-A3B-NVFP4.basalt --local-dir /workspace/basalt/models
cp boot.sh serve-basalt.sh basalt-*.json /workspace/
```

## Traps

- `/workspace` (network volume) refuses chown: `tar` without `--no-same-owner` exits 2, and `tar ... && boot.sh`
  then crash-loops the container (uptime 0, no ports).

- Basalt `/v1/models` answers while the model still loads: wait for `status.value == "loaded"`, not HTTP 200.
- The release's Python front end needs `requirements.txt` (`jinja2` missing otherwise); the image's venv is `/opt/sglang`,
  which SSH sessions do not get (PID 1's env holds `PATH`/`VIRTUAL_ENV`/`LLM_API_KEY`; the scripts read `/proc/1/environ`).
- Without an alias Basalt reports the model as `ckpt`; the config's `alias` sets `qwen4-35b-a3b`.
- No-think: `chat_template_kwargs.reasoning_effort = "off"` (Basalt reads it before top-level `reasoning_effort`).
- SGLang baseline flags, if needed again: `--no-ple-offload-embedding --mem-fraction-static 0.85 --chunked-prefill-size 8192
  --qsa-indexer-dtype fp8_e4m3 --mamba-ssm-dtype bfloat16 --linear-attn-{prefill,decode}-backend flashinfer
  --speculative-algorithm DFLASH --speculative-draft-model-path RadixArk/Qwen4-35B-A3B-Dflash2 --speculative-dflash-block-size 8
  --speculative-use-block-verification --speculative-draft-kv-cache-dtype bf16 --reasoning-parser qwen4 --tool-call-parser qwen4`;
  first start ~7 min (FlashInfer autotune + graph capture). FlashSpec (594 tok/s claim) was skipped: 16K max context.
- Stop: `podStop` keeps the volume (resume = boot.sh brings Basalt up in ~1 min); `podTerminate` deletes it.
