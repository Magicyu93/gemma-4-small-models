#!/usr/bin/env python
"""Start vLLM for a Gemma 4 small model the way the scorer does, using the official
adk_submission.server.VllmServer to build the command line.

Scorer settings (HARNESS_README section 3.1/3.3): tool_call_parser=gemma4, reasoning_parser=gemma4,
max_model_len=32768, gpu_memory_utilization=0.90, LoRA adapters from the submission's adapters/.
Everything else is VllmConfig's own defaults (incl. the gemma4 reasoning_config and
--no-scheduler-reserve-full-isl).

The only additions are LOCAL_EXTRA below. They are needed to start on a 12/16 GB consumer card and
change memory use / kernel selection only, not what the model generates:
  * served-model-name = the agent.yaml alias, because swegemma sends that alias as the "model" field
  * multimodal inputs off (text-only tasks); vLLM otherwise profiles a dummy video and OOMs
  * max-num-seqs 16 (default 256 OOMs the sampler warm-up)
  * inductor combo-kernel benchmarking + compile-time autotune off: both clone the 4-5 GiB per-layer
    embedding table into random tensors and OOM at startup

usage: .venv/bin/python scripts/serve.py e4b|e2b [--submission DIR] [--gpu N] [--port P] [--print]
"""
import argparse
import json
import os
import sys

from adk_submission import discover_adapters
from adk_submission.server import VllmConfig, VllmServer

MODELS = {  # size -> (HF repo, default GPU, default port)
    "e4b": ("google/gemma-4-E4B-it-qat-w4a16-ct", 1, 8001),  # GPU1 = RTX 5070 Ti 16 GB
    "e2b": ("google/gemma-4-E2B-it-qat-w4a16-ct", 0, 8002),  # GPU0 = RTX 4070 SUPER 12 GB
}

ap = argparse.ArgumentParser()
ap.add_argument("size", choices=MODELS)
ap.add_argument("--submission", help="submission dir; its adapters/ are mounted like the scorer does")
ap.add_argument("--gpu", type=int)
ap.add_argument("--port", type=int)
ap.add_argument("--max-num-seqs", type=int, default=16)
ap.add_argument("--print", action="store_true", help="print the command and exit")
args = ap.parse_args()

repo, gpu, port = MODELS[args.size]
alias = f"gemma-4-{args.size}-it-qat-w4a16-ct"

LOCAL_EXTRA = [
    "--served-model-name", alias, f"google/{alias}",
    "--limit-mm-per-prompt", json.dumps({"image": 0, "audio": 0, "video": 0}),
    "--max-num-seqs", str(args.max_num_seqs),
    "--compilation-config", json.dumps({"inductor_compile_config": {
        "combo_kernels": True, "benchmark_combo_kernel": False,
        "triton.autotune_at_compile_time": False}}),
]

config = VllmConfig(
    model=repo,
    port=args.port or port,
    tool_call_parser="gemma4",
    reasoning_parser="gemma4",
    max_model_len=32768,
    gpu_memory_utilization=0.90,
    enable_lora=True,
    max_loras=8,
    max_lora_rank=128,
    extra_args=LOCAL_EXTRA,
)
manifest = discover_adapters(args.submission) if args.submission else None
cmd = VllmServer(config, adapter_manifest=manifest).build_cmd()

print(" ".join(cmd), flush=True)
if args.print:
    sys.exit(0)
os.environ["CUDA_VISIBLE_DEVICES"] = str(args.gpu if args.gpu is not None else gpu)
os.execv(cmd[0], cmd)
