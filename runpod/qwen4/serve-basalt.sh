#!/bin/bash
# Qwen4-35B-A3B on Basalt v0.7.2 (DFlash2 drafter). $1 = config basalt-$1.json: MXFP8, NVFP4 (fastest) or UNBOUND (nokeepai abliterated, Q8_0 PLE).
export $(tr "\0" "\n" < /proc/1/environ | grep -E "^(LLM_API_KEY)=" | xargs)
umask 077; printf "%s\n" "$LLM_API_KEY" > /workspace/.llm_api_key
cd /workspace/basalt/basalt-v0.7.2-linux-x64
export PATH=/workspace/basalt/venv/bin:$PATH VIRTUAL_ENV=/workspace/basalt/venv
exec bin/basalt serve --config /workspace/basalt-${1:-MXFP8}.json --api-key-file /workspace/.llm_api_key
