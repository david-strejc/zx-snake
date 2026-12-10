#!/bin/bash
# Pod entrypoint (dockerArgs runs /workspace/boot.sh): sshd for PUBLIC_KEY, builds the volume on first boot
# (Basalt release + venv + packs), then serves on :8000. $PACK picks basalt-$PACK.json (default MXFP8).
mkdir -p /root/.ssh
( apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server \
  && mkdir -p /run/sshd && echo "$PUBLIC_KEY" > /root/.ssh/authorized_keys && chmod 700 /root/.ssh \
  && chmod 600 /root/.ssh/authorized_keys && /usr/sbin/sshd ) > /workspace/sshd.log 2>&1 &
(
  set -e; V=v0.7.2; B=/workspace/basalt; mkdir -p $B/models; cd $B
  if [ ! -x $B/basalt-$V-linux-x64/bin/basalt ]; then
    curl -fsSL https://github.com/jesdga95/basalt/releases/download/$V/basalt-$V-linux-x64.tar.gz | tar xz
    command -v uv >/dev/null || python3 -m pip install -q uv
    uv venv -p 3.12 $B/venv && VIRTUAL_ENV=$B/venv uv pip install -r basalt-$V-linux-x64/requirements.txt
  fi
  M=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["models"][0]["model"])' /workspace/basalt-${PACK:-MXFP8}.json)
  if [ ! -s "$M" ]; then
    case "$M" in *Unbound*) R=nokeepai/Qwen4-35B-A3B-Unbound-Basalt;; *) R=jesdga/Qwen4-35B-A3B-Basalt;; esac
    HF_XET_HIGH_PERFORMANCE=1 python3 -c 'import sys;from huggingface_hub import hf_hub_download as d;d(sys.argv[1],sys.argv[2],local_dir=sys.argv[3])' "$R" "$(basename "$M")" $B/models
  fi
  echo BUILD_DONE
) > /workspace/build.log 2>&1 && setsid nohup bash /workspace/serve-basalt.sh ${PACK:-MXFP8} </dev/null >/workspace/basalt.log 2>&1 &
sleep infinity
