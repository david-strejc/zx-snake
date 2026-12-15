# Kecal — Czech/Slovak voice chat on one RunPod RTX PRO 6000

> **Terminated 2026-12-15** (pod `6mzqz8pkrwgahk`, `podTerminate`, volume gone). David's verdict after talking to it live:
> the stack is "horrible", STT worst on his real microphone, although synthetic test speech transcribed exactly.
> Not diagnosed: no live utterance was recorded before the stop. A rerun starts with the recordings in
> `/workspace/rec/` (app writes WAV + transcript + reply) and an A/B against another STT on the same files.

Cascade on one card, browser in, browser out:

| stage | model | where |
|---|---|---|
| VAD | Silero v5 in the browser (`@ricky0123/vad-web` 0.0.31) | client |
| STT | `nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-NVFP4` (vLLM 0.32 + NeMo Speech plugin) | `127.0.0.1:8002`, GPU fraction `ASR_GPU_FRACTION` (0.32) |
| LLM | `RedHatAI/gemma-4-31B-it-FP8-block` (Gemma 4 31B, 8-bit) on the same vLLM 0.33 venv, thinking off | `127.0.0.1:8001`, GPU fraction `LLM_GPU_FRACTION` (0.58) |
| TTS | `Supertone/supertonic-3` (pip `supertonic`, ONNX on CPU, 8 threads), voices F1-F5, M1-M5, `lang` cs/sk | in `app.py` |
| app | FastAPI websocket `app.py` + `index.html` | `:8000` → `https://<POD_ID>-8000.proxy.runpod.net/?k=<APP_TOKEN>` |

With UI language `auto`, `detect_lang` scores the transcript (ř ě ů vs ä ô ĺ ľ ŕ, plus common words such as
jsem/som, se/sa, co/čo) and the turn goes to the LLM with "(Odpověz česky.)" or "(Odpovedz po slovensky.)"; Supertonic
voices it in the same language. A UI pick of čeština/slovenčina forces it. Replies are spoken sentence by sentence as they stream.
Barge-in ("skákat do řeči") is off by default: with speakers the mic would hear the bot; turn it on with headphones.

## Deploy / stop

- `./deploy.sh` (secure cloud, `CLOUD=COMMUNITY` to override): image `lmsysorg/sglang:qwen4` (CUDA 13 userland, `nvcc` for
  FlashInfer), 150 GB volume, ports `8000/http,22/tcp`. Tokens and `POD_ID` go to `~/.config/runpod-voice-cz.env`.
- First boot runs `build.sh` (idempotent: NeMo Speech venv with vLLM, both models, app venv, Supertonic assets), then
  `serve.sh` starts ASR → LLM → app, skipping a server that already answers. Logs: `/workspace/{build,asr,llm,serve}.log`.
- Why not Qwen4 on Basalt (first try, 2026-12-15): its Czech and Slovak read as translated (David's verdict), and
  it ignored the `[cs]` tag format. Gemma 4 31B FP8 replaced it.
- Traps: ONNX Runtime's default thread count (128 visible cores) against the pod's 13.6-core quota made Supertonic
  take 8.9 s per sentence; 8 threads take 0.8 s. `onnxruntime-gpu` was slower (1.8 s, memcpy nodes). The first ASR
  request compiles FlashInfer kernels (32 s), so the app warms up all three models at start. `pkill -f` is refused by
  the agent hooks; kill PIDs from `ps -eo pid,args`.
- Stop with `podStop` (keeps the volume, resume re-serves without the build); `podTerminate` deletes everything.
- Update the app on a running pod: `scp app.py index.html root@<ip>:/workspace/app/` and restart uvicorn
  (kill the uvicorn PID, then `export $(tr "\0" "\n" </proc/1/environ | grep ^APP_TOKEN=); cd /workspace/app && setsid nohup venv/bin/uvicorn app:app --host 0.0.0.0 --port 8000 </dev/null >>/workspace/serve.log 2>&1 &`).
