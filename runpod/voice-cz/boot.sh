#!/bin/bash
# Pod entrypoint: sshd, one-time volume build (build.sh), then serve.sh: ASR vLLM :8002, Gemma vLLM :8001, voice app :8000.
mkdir -p /root/.ssh
( apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server libsndfile1 ffmpeg \
  && mkdir -p /run/sshd && echo "$PUBLIC_KEY" > /root/.ssh/authorized_keys && chmod 700 /root/.ssh \
  && chmod 600 /root/.ssh/authorized_keys && /usr/sbin/sshd ) > /workspace/sshd.log 2>&1 &
export HF_HOME=/workspace/hf HF_XET_HIGH_PERFORMANCE=1 PATH=/usr/local/cuda/bin:/root/.local/bin:$PATH
bash /workspace/build.sh > /workspace/build.log 2>&1 && setsid nohup bash /workspace/serve.sh </dev/null >/workspace/serve.log 2>&1 &
sleep infinity
