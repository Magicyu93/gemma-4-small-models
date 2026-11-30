#!/usr/bin/env bash
# One-time setup for local evaluation with the official, unmodified competition harness.
#
# Needs: Linux x86_64, an NVIDIA GPU with 12+ GB (CUDA 12.8 driver), Docker, uv, and the Kaggle CLI logged in
# with the competition rules accepted (https://www.kaggle.com/competitions/gemma-4-developer-agent).
#
# Steps (each is skipped when its output already exists):
#   1. competition data      -> competition_data/      (Kaggle competition download)
#   2. official wheelhouse   -> official_wheelhouse/   (Kaggle dataset metric/gemma-4-developer-agent-wheelhouse)
#   3. Python env            -> .venv/                 (official wheels by file + requirements.lock.txt)
#   4. sandbox images        -> swebench-sandbox:official, swebench-sandbox:official-httpbin
#   5. corrected-dependency task folders -> local_env/envs/   (scripts/local_env/build_envs.py)
# Model weights are fetched by vLLM from Hugging Face on first serve (google/gemma-4-E4B-it-qat-w4a16-ct).
set -euo pipefail
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null || { echo "missing: $1 ($2)" >&2; exit 1; }; }
need uv "https://docs.astral.sh/uv/"
need docker "https://docs.docker.com/engine/install/"
need kaggle "pip install kaggle, then put your API token in ~/.kaggle/"
need unzip "apt install unzip"

# 1. competition data
if [[ ! -f competition_data/tasks.jsonl ]]; then
  mkdir -p competition_data
  kaggle competitions download -c gemma-4-developer-agent -p competition_data
  unzip -q competition_data/gemma-4-developer-agent.zip -d competition_data
  rm competition_data/gemma-4-developer-agent.zip
fi

# 2. official wheelhouse (harness packages + the competition's patched vLLM)
if ! ls official_wheelhouse/swegemma-*.whl >/dev/null 2>&1; then
  mkdir -p official_wheelhouse
  kaggle datasets download metric/gemma-4-developer-agent-wheelhouse -p official_wheelhouse --unzip
fi

# 3. Python env. The wheelhouse's prometheus-fastapi-instrumentator 8.1.0 declares starlette>=1 while google-adk
#    pins starlette<1 (the resolver's fallback, 7.1.0, crashes vLLM's API server), and one OpenTelemetry pin is
#    off as well. So the exact package set of the env the results came from is installed with --no-deps.
if [[ ! -x .venv/bin/swegemma ]]; then
  uv venv -p 3.12 .venv
  uv pip install --python .venv/bin/python --no-deps \
    --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match \
    -r requirements.lock.txt official_wheelhouse/*.whl
fi

# 4. sandbox images: the official one, unchanged, and a variant with pytest-httpbin for the requests tasks
if ! docker image inspect swebench-sandbox:official >/dev/null 2>&1; then
  docker build -t swebench-sandbox:official -f competition_data/docker/Dockerfile.sandbox competition_data/docker
fi
if ! docker image inspect swebench-sandbox:official-httpbin >/dev/null 2>&1; then
  ctx=$(mktemp -d)
  uvx pip download --no-deps --only-binary :all: pytest-httpbin==2.1.0 -d "$ctx"
  cp scripts/task_validity/Dockerfile.httpbin "$ctx/Dockerfile"
  docker build -t swebench-sandbox:official-httpbin "$ctx"
  rm -rf "$ctx"
fi

# 5. task folders with corrected dependencies (what scripts/eval_fixed.sh runs on)
if [[ ! -f local_env/envs/manifest.json ]]; then
  .venv/bin/python scripts/local_env/build_envs.py
fi

echo "setup done. Next: README.md, section 'Run'."
