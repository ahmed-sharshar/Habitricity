#!/usr/bin/env bash
# Serve Qwen3.8-27B with vLLM (environment: requirements-server.txt), with the settings of the paper.
#
#   GPUS=0,1 PORT=8038 scripts/serve_qwen.sh
#   GPUS=2,3 PORT=8041 scripts/serve_qwen.sh      # optional second server; list both in PVS_LOCAL_LLM_URL
#
# MODEL can be a local folder. The weights take 52 GB; the paper used two 48 GB GPUs per server.
set -euo pipefail
GPUS=${GPUS:-0,1}
REVISION=()
if [ -z "${MODEL:-}" ]; then MODEL=Qwen/Qwen3.8-27B REVISION=(--revision 37561816e66b5b9153b1b64c10968c18c1e6f4a0); fi
export CUDA_VISIBLE_DEVICES=$GPUS
exec vllm serve "$MODEL" "${REVISION[@]}" --served-model-name qwen3.8-27b --host 127.0.0.1 --port "${PORT:-8038}" \
    --tensor-parallel-size "$(awk -F, '{print NF}' <<< "$GPUS")" --dtype bfloat16 --max-model-len 131072 \
    --gpu-memory-utilization 0.80 --disable-custom-all-reduce --reasoning-parser qwen3 \
    --limit-mm-per-prompt '{"image": 0, "video": 0}' --seed 0
