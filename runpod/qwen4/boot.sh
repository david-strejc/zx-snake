#!/bin/bash
# Pod entrypoint (dockerArgs "bash /workspace/boot.sh"): sshd for PUBLIC_KEY, then Qwen4 on Basalt (NVFP4 pack) on :8000.
mkdir -p /root/.ssh
( apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server \
  && mkdir -p /run/sshd && echo "$PUBLIC_KEY" > /root/.ssh/authorized_keys && chmod 700 /root/.ssh \
  && chmod 600 /root/.ssh/authorized_keys && /usr/sbin/sshd ) > /workspace/sshd.log 2>&1 &
setsid nohup bash /workspace/serve-basalt.sh NVFP4 </dev/null >/workspace/basalt.log 2>&1 &
sleep infinity
