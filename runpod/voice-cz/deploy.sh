#!/usr/bin/env bash
# Deploy the CZ/SK voice pod (RTX PRO 6000, secure cloud). Writes pod id + tokens to ~/.config/runpod-voice-cz.env.
set -euo pipefail
cd "$(dirname "$0")"; set -a; . ../../.env; set +a
CFG=~/.config/runpod-voice-cz.env
[ -s $CFG ] || { umask 077; printf 'APP_TOKEN=%s\n' "$(openssl rand -hex 12)" > $CFG; }
. $CFG
T=$(mktemp -d); mkdir $T/app; cp boot.sh build.sh serve.sh $T/; cp app.py index.html $T/app/
B64=$(tar -C $T -cz . | base64 -w0); rm -r $T
ARGS="bash -c \"echo $B64 | base64 -d | tar xz --no-same-owner -C /workspace; exec bash /workspace/boot.sh\""
Q=$(jq -n --arg args "$ARGS" --arg pk "$(cat ~/.ssh/id_ed25519.pub)" --arg at "$APP_TOKEN" --arg cloud "${CLOUD:-SECURE}" '{query:
 "mutation($i: PodFindAndDeployOnDemandInput!){ podFindAndDeployOnDemand(input:$i){ id desiredStatus costPerHr machine{ gpuDisplayName } } }",
 variables:{i:{cloudType:$cloud, gpuCount:1, gpuTypeId:"NVIDIA RTX PRO 6000 Blackwell Server Edition", name:"voice-cz",
  imageName:"lmsysorg/sglang:qwen4", containerDiskInGb:60, volumeInGb:150, volumeMountPath:"/workspace",
  ports:"8000/http,22/tcp", dockerArgs:$args, env:[{key:"PUBLIC_KEY",value:$pk},{key:"APP_TOKEN",value:$at}]}}}')
R=$(curl -s https://api.runpod.io/graphql -H "Authorization: Bearer $RUNPOD_API_KEY" -H 'Content-Type: application/json' -d "$Q")
echo "$R" | jq -c .
ID=$(echo "$R" | jq -r '.data.podFindAndDeployOnDemand.id // empty'); [ -n "$ID" ]
sed -i '/^POD_ID=/d' $CFG; echo "POD_ID=$ID" >> $CFG
echo "URL: https://$ID-8000.proxy.runpod.net/?k=<APP_TOKEN from $CFG>"
