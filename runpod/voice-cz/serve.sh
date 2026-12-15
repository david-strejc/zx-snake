#!/bin/bash
# Starts ASR (Nemotron 3.5 Transcribe) on :8002, then the LLM (Gemma 4 31B FP8) on :8001, both vLLM, local only,
# then the voice app on :8000. Each vLLM reserves a fixed GPU fraction; a server already answering is left running.
export $(tr "\0" "\n" < /proc/1/environ | grep -E "^APP_TOKEN=" | xargs)
export HF_HOME=/workspace/hf PATH=/usr/local/cuda/bin:$PATH
W=/workspace
up() { curl -sf -o /dev/null "http://127.0.0.1:$1/v1/models"; }
wait_up() { for i in $(seq 1 900); do up $1 && return 0; sleep 2; done; echo "timeout :$1"; exit 1; }
source $W/nemo-speech/.venv/bin/activate
COMMON="--trust-remote-code --enable-chunked-prefill --no-async-scheduling"
up 8002 || VLLM_PLUGINS=nemo_speechlm VLLM_MAX_AUDIO_DECODE_DURATION_S=120 VLLM_MAX_AUDIO_CLIP_FILESIZE_MB=20 \
  VLLM_USE_V2_MODEL_RUNNER=0 VLLM_DISABLED_KERNELS=FlashInferFP8ScaledMMLinearKernel \
  setsid nohup vllm serve $W/models/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-NVFP4 \
  --host 127.0.0.1 --port 8002 --served-model-name asr $COMMON \
  --dtype bfloat16 --kv-cache-dtype fp8 --gpu-memory-utilization ${ASR_GPU_FRACTION:-0.32} \
  --max-model-len 8192 --max-num-batched-tokens 4096 --max-num-seqs 4 --no-enable-prefix-caching \
  --use-replayssm --mamba-backend flashinfer --mamba-cache-mode none --mm-processor-cache-gb 0 \
  --limit-mm-per-prompt '{"audio":{"count":1,"length":1920000}}' \
  --speculative-config '{"method":"mtp","num_speculative_tokens":8}' \
  --reasoning-parser nemotron_v3 --trust-request-mm-kwargs </dev/null > $W/asr.log 2>&1 &
wait_up 8002
up 8001 || VLLM_PLUGINS= setsid nohup vllm serve $W/models/gemma-4-31B-it-FP8-block \
  --host 127.0.0.1 --port 8001 --served-model-name llm $COMMON \
  --gpu-memory-utilization ${LLM_GPU_FRACTION:-0.58} --max-model-len 16384 --max-num-seqs 4 \
  --limit-mm-per-prompt '{"image":0}' </dev/null > $W/llm.log 2>&1 &
wait_up 8001
deactivate
cd $W/app && exec venv/bin/uvicorn app:app --host 0.0.0.0 --port 8000 --ws-ping-interval 20
