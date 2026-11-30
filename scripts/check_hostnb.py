# Checks copied from the host's Getting Started notebook (cells 4, 8, 10, 12), run against an unzipped submission.
import os, re, sys, zipfile, yaml, warnings, logging
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
from pathlib import Path
from adk_submission import discover_adapters, validate_directory
from adk_submission.discovery import discover_declared_models
from swegemma.config import ALLOWED_ADAPTER_EXTENSIONS, ALLOWED_SUBMISSION_EXTENSIONS, MAX_SUBMISSION_SIZE_BYTES, EvalConfig, build_submission_limits
from adk_submission import ModelRegistry
AGENT_DIR = Path(sys.argv[1]); zip_path = Path(sys.argv[2])
ALLOWED_MODEL_NAMES = frozenset({'gemma-4-31b-it-qat-w4a16-ct','gemma-4-12b-it-qat-w4a16-ct','gemma-4-e4b-it-qat-w4a16-ct','gemma-4-e2b-it-qat-w4a16-ct'})
_SAFE_PATH_COMPONENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
# cell 8
declared_models = discover_declared_models(AGENT_DIR)
assert len(declared_models) == 1, f'Expected exactly 1 declared model, got: {sorted(declared_models)}'
declared_model = next(iter(declared_models))
assert declared_model in ALLOWED_MODEL_NAMES, f'Unsupported model {declared_model!r}'
print("cell 8: model", declared_model, "-> weights path /kaggle/input/models/google/gemma-4/other/%s/2" % declared_model)
adapters = discover_adapters(str(AGENT_DIR), adapter_extensions=ALLOWED_ADAPTER_EXTENSIONS)
adapter_map = getattr(adapters, 'adapters', None) or {}
for a in adapter_map: assert _SAFE_PATH_COMPONENT.fullmatch(a)
print("cell 8: adapters", list(adapter_map), "(enable_lora =", bool(adapter_map), ")")
# cell 10
eval_config_file = next((c for name in ('eval_config.yaml','eval_config.yml') if (c := AGENT_DIR/name).is_file()), None)
raw = yaml.safe_load(eval_config_file.read_text(encoding='utf-8')) or {}
es = raw.get('evaluation', raw)
timeout_seconds = int(es.get('timeout_seconds', 300))
verification_timeout_seconds = int(es.get('verification_timeout_seconds', 300))
max_tool_calls = int(es.get('max_tool_calls', 100))
max_time_minutes = float(es.get('max_time_minutes', 60.0))
turns_raw = es.get('max_turns', es.get('max_llm_calls'))
max_turns = int(turns_raw) if turns_raw is not None else None
print(f"cell 10: timeout={timeout_seconds}s verify_timeout={verification_timeout_seconds}s tool_calls={max_tool_calls} minutes={max_time_minutes} turns={max_turns}")
limits, gen = build_submission_limits()
cfg = EvalConfig(tasks_path=Path('competition_data/tasks.jsonl'), snapshots_dir=Path('competition_data/snapshots'), results_dir=Path('/tmp/x'),
    submission_dir=AGENT_DIR, models=ModelRegistry(), sandbox='subprocess', timeout_seconds=timeout_seconds,
    verification_timeout_seconds=verification_timeout_seconds, max_time_minutes=max_time_minutes, max_tool_calls=max_tool_calls,
    max_turns=max_turns, limits=limits, generation_constraints=gen, adapter_manifest=adapters)
print("cell 10: EvalConfig budget ->", cfg.budget)
# cell 12
for dp, dns, fns in os.walk(AGENT_DIR, followlinks=False):
    for n in (*dns, *fns): assert not (Path(dp)/n).is_symlink()
validate_directory(AGENT_DIR, limits=limits)
with zipfile.ZipFile(zip_path) as zf:
    infos = zf.infolist(); total = sum(i.file_size for i in infos)
    assert total <= MAX_SUBMISSION_SIZE_BYTES
    for i in infos:
        if not i.is_dir(): assert Path(i.filename).suffix.lower() in ALLOWED_SUBMISSION_EXTENSIONS, i.filename
    assert 'agent.yaml' in zf.namelist()
print(f"cell 12: no symlinks, validate_directory OK, {total} bytes <= limit, extensions in {sorted(ALLOWED_SUBMISSION_EXTENSIONS)}")
print("HOST NOTEBOOK CHECKS PASSED")
