#!/bin/bash
# Idempotent volume build (NeMo Speech vLLM venv, ASR + LLM checkpoints, app venv + Supertonic 3); each step skips when done.
set -ex
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
W=/workspace
S=$W/nemo-speech
if [ ! -x $S/.venv/bin/vllm ]; then
  [ -d $S ] || git clone --depth 1 https://github.com/NVIDIA-NeMo/Speech.git $S
  cd $S && uv venv --python 3.13 .venv
  UV_PROJECT_ENVIRONMENT=$S/.venv uv sync --extra asr --extra vllm --locked --no-install-project
  uv pip install --python .venv/bin/python --no-deps -e .
  uv pip install --python .venv/bin/python --no-deps av==19.0.2 opencv-python-headless==5.0.0.93
fi
M=$W/models/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-NVFP4
[ -s $M/model-ctc-bf16.safetensors ] || $S/.venv/bin/hf download nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-NVFP4 --local-dir $M &
G=$W/models/gemma-4-31B-it-FP8-block
[ -s $G/config.json ] || $S/.venv/bin/hf download RedHatAI/gemma-4-31B-it-FP8-block --local-dir $G &
if [ ! -x $W/app/venv/bin/uvicorn ]; then
  uv venv -p 3.12 $W/app/venv && VIRTUAL_ENV=$W/app/venv uv pip install fastapi 'uvicorn[standard]' httpx supertonic numpy soundfile
  $W/app/venv/bin/python -c 'from supertonic import TTS; TTS(model="supertonic-3", auto_download=True)'
fi
wait
echo BUILD_DONE
