#!/usr/bin/env bash
# Advertise fake nvidia.com/gpu capacity on 2 workers (2 GPUs each)
set -euo pipefail
for node in pending-lab-worker pending-lab-worker2; do
  kubectl patch node "$node" --subresource=status --type=json \
    -p '[{"op":"add","path":"/status/capacity/nvidia.com~1gpu","value":"2"}]' >/dev/null
  kubectl label node "$node" accelerator=nvidia-fake --overwrite >/dev/null
  echo "patched $node with 2 fake GPUs"
done
