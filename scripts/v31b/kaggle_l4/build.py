#!/usr/bin/env python3
"""Build a private Kaggle 4x L4 timing kernel from l4_timing_template.py. The per-task limits come from the
submission's own eval_config.yaml (as on the scorer); the submission's model lines are rewritten per model.
usage: build.py OUT_DIR [--models 31b,e4b] [--slug NAME] [--src zips/v16_a4_31b/src] [--tasks FILE] [--max-hours 10]
Then: uvx --from 'kaggle>=1.7' --with six kaggle kernels push -p OUT_DIR
"""
import base64, io, json, random, sys, tarfile
from pathlib import Path

P = Path(__file__).resolve().parents[3]
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d
max_hours = float(arg("--max-hours", "10"))
names = {"31b": "gemma-4-31b-it-qat-w4a16-ct", "e4b": "gemma-4-e4b-it-qat-w4a16-ct"}
models = [names[m] for m in arg("--models", "31b,e4b").split(",")]
slug = arg("--slug", "l4-timing-31b-vs-e4b")

# Same 8 tasks as the API full runs + 4 more valid112 tasks (fixed seed).
tasks_file = arg("--tasks", None)
base = ["fastapi_14786", "rich_3471", "requests_6644", "rich_3905", "fastapi_14463", "fastapi_5077", "rich_3894", "rich_3130"]
valid = sorted(l.strip() for l in open(P / "task_lists/gradeable_correct_deps.txt") if l.strip())
extra = random.Random(11).sample([t for t in valid if t not in base], 4)
task_ids = [l.strip() for l in open(tasks_file) if l.strip()] if tasks_file else base + extra

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    src = P / arg("--src", "zips/v16_a4_31b/src")
    for f in sorted(src.rglob("*")):
        if f.is_file() and f.suffix != ".pyc" and f.name != "SMOKE_OK" and "__pycache__" not in f.parts:
            tf.add(f, arcname=str(f.relative_to(src)))
b64 = base64.b64encode(buf.getvalue()).decode()

code = (Path(__file__).parent / "l4_timing_template.py").read_text()
code = (code.replace("__TASK_IDS__", json.dumps(task_ids)).replace("__MODELS__", json.dumps(models))
        .replace("__MAX_HOURS__", repr(max_hours)).replace("__SUB_B64__", b64))
(out / "l4_timing.py").write_text(code)
import os
user = os.environ.get("KAGGLE_USERNAME", "")  # your Kaggle username (kaggle config view)
meta = {
    "id": f"{user or 'USERNAME'}/{slug}", "title": slug, "code_file": "l4_timing.py", "language": "python",
    "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_tpu": False, "enable_internet": False,
    "dataset_sources": ["metric/gemma-4-developer-agent-wheelhouse"], "kernel_sources": [],
    "competition_sources": ["gemma-4-developer-agent"],
    "model_sources": [f"google/gemma-4/Other/{m}/2" for m in models],
    "machine_shape": "NvidiaL4",
    # same image as the host's Getting Started notebook: the wheelhouse is cp312 (the latest image is Python 3.13)
    "docker_image_pinning_type": "original",
    "docker_image": "gcr.io/kaggle-private-byod/python@sha256:37c64f7dd9c54116ecd1bcc88817c5469b88387388fade02bfa8bf3fc647d461",
}
(out / "kernel-metadata.json").write_text(json.dumps(meta, indent=2))
print("tasks:", task_ids)
print("models:", models, "src:", src, "->", out)
