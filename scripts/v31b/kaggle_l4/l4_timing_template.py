# Kaggle 4x L4 timing run (private notebook, not a submission): the scorer's setup copied from the host's Getting
# Started notebook (wheel install, VllmConfig, EvalConfig incl. compaction/caching, subprocess sandbox, sequential
# tasks). Runs the v16_a4 submission on the same tasks with 31B first, then E4B, and records per task: phase-1 wall
# time (sandbox setup + agent), agent time, total wall incl. verification, tool/LLM calls, resolved; plus vLLM
# startup time and a decode/prefill microbenchmark per model. Built by scripts/v31b/kaggle_l4/build.py.
import base64, glob, importlib, io, json, logging, os, shutil, subprocess, sys, tarfile, time
from pathlib import Path

T0 = time.time()
os.environ.update({'TRANSFORMERS_NO_TF': '1', 'TRANSFORMERS_NO_FLAX': '1', 'TRANSFORMERS_OFFLINE': '1',
    'VLLM_NO_USAGE_STATS': '1', 'VLLM_WORKER_MULTIPROC_METHOD': 'spawn', 'VLLM_ENGINE_READY_TIMEOUT_S': '1200',
    'VLLM_MEMORY_PROFILER_ESTIMATE_CUDAGRAPHS': '1', 'NCCL_DEBUG': 'WARN', 'LITELLM_LOCAL_MODEL_COST_MAP': 'True',
    'LITELLM_TELEMETRY': 'False', 'LITELLM_LOG': 'WARNING', 'PYTORCH_CUDA_ALLOC_CONF': 'expandable_segments:True',
    'OTEL_SDK_DISABLED': 'true', 'OTEL_PYTHON_DISABLED': 'true'})
os.environ.setdefault('OPENAI_API_KEY', 'EMPTY'); os.environ.setdefault('LOCAL_API_KEY', 'EMPTY')

OUT = Path('/kaggle/working/l4_timing'); OUT.mkdir(parents=True, exist_ok=True)
SUMMARY = OUT / 'summary.jsonl'


def log(**kw):
    kw['t'] = round(time.time() - T0, 1)
    print(json.dumps(kw), flush=True)
    with SUMMARY.open('a') as f:
        f.write(json.dumps(kw) + '\n')


def configure_logging():
    for name in ('LiteLLM', 'LiteLLM Router', 'LiteLLM Proxy', 'litellm', 'httpx', 'httpcore', 'openai', 'urllib3',
                 'opentelemetry', 'opentelemetry.context'):
        lg = logging.getLogger(name); lg.setLevel(logging.WARNING)
        if 'litellm' in name.lower():
            lg.propagate = False; lg.handlers.clear()


configure_logging()
log(event='pre_install', python=sys.version.split()[0],
    gpus=subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'],
                        capture_output=True, text=True).stdout.strip().splitlines())
WHEELHOUSE_DIR = Path('/kaggle/input/datasets/metric/gemma-4-developer-agent-wheelhouse')
if not WHEELHOUSE_DIR.exists():
    cands = glob.glob('/kaggle/input/**/gemma-4-developer-agent-wheelhouse', recursive=True)
    WHEELHOUSE_DIR = Path(cands[0]) if cands else WHEELHOUSE_DIR
for pat in ('/usr/local/lib/python*/dist-packages/*cutlass*.pth', '/usr/local/lib/python*/site-packages/*cutlass*.pth'):
    for pth in glob.glob(pat):
        try: os.unlink(pth)
        except OSError: pass
tmp_whl = Path('/tmp/wheelhouse'); tmp_whl.mkdir(parents=True, exist_ok=True)
for w in WHEELHOUSE_DIR.glob('*.whl'):
    if 'cutlass' in w.name.lower(): continue
    tn = w.name.replace('cu128', '+cu128') if ('cu128' in w.name and '+' not in w.name) else w.name
    if not (tmp_whl / tn).exists():
        try: os.symlink(w, tmp_whl / tn)
        except OSError: shutil.copyfile(w, tmp_whl / tn)
wheels = sorted(str(w) for w in tmp_whl.glob('*.whl'))
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--no-deps', '--force-reinstall', *wheels], check=True)
importlib.invalidate_caches(); configure_logging()

import asyncio, concurrent.futures, re  # noqa: E402
import torch, litellm, httpx  # noqa: E402
from adk_submission import VllmConfig, VllmServer, discover_adapters  # noqa: E402
from swegemma.config import ALLOWED_ADAPTER_EXTENSIONS, EvalConfig, build_submission_limits  # noqa: E402
from swegemma.models import load_tasks  # noqa: E402
from swegemma.evaluate import Evaluator  # noqa: E402
from google.adk.agents.context_cache_config import ContextCacheConfig  # noqa: E402
from google.adk.apps._configs import EventsCompactionConfig  # noqa: E402
litellm.drop_params = True

gpu_names = [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]
log(event='env', gpus=gpu_names, wheels=len(wheels), install_s=round(time.time() - T0, 1))

DATA_DIR = Path('/kaggle/input/competitions/gemma-4-developer-agent')
if not DATA_DIR.exists():
    DATA_DIR = Path(glob.glob('/kaggle/input/**/tasks.jsonl', recursive=True)[0]).parent
TASK_IDS = __TASK_IDS__
MODELS = __MODELS__
MAX_HOURS = __MAX_HOURS__      # stop starting new tasks after this much kernel time (outputs must still be saved)
ABORT_N = 4                     # helper check: stop a model if the helpers fail in 3 of its first ABORT_N tasks
SUB_B64 = '__SUB_B64__'
tasks = {t.instance_id: t for t in load_tasks(DATA_DIR / 'tasks.jsonl')}
GRAPH_DIR, EMB_DIR = str(DATA_DIR / 'graphs'), str(DATA_DIR / 'embeddings')


def run_sync(fn):
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(fn())).result()


HELPER_RE = re.compile(r'(?:^|&&\s*|;\s*)(view|search|tests|review|repro)\b')


def helper_stats(trace_path):
    """Helper calls, helper calls that failed with the hardcoded /workspace path or hit the command timeout, and all
    command timeouts in one ATIF trace."""
    st = {'helper_calls': 0, 'helper_fail': 0, 'cmd_timeouts': 0}
    try:
        d = json.load(open(trace_path))
    except Exception:
        return st
    for s in d.get('steps', []):
        obs = json.dumps(s.get('observation') or '')
        for tc in s.get('tool_calls') or []:
            a = tc.get('arguments') if isinstance(tc.get('arguments'), dict) else {}
            cmd = a.get('command', '') if tc.get('function_name') == 'run_command' else ''
            to = 'TimeoutExceeded' in obs
            st['cmd_timeouts'] += to
            if cmd and HELPER_RE.search(cmd):
                st['helper_calls'] += 1
                st['helper_fail'] += to or "No such file or directory: '/workspace'" in obs or 'under /workspace.' in obs
    return st


def microbench(base_url, alias):
    """Decode speed (thinking off, 600 tokens forced by min_tokens) and prefill speed (~8k new tokens)."""
    url = base_url.rstrip('/') + '/chat/completions'
    res = {}
    with httpx.Client(timeout=600) as c:
        for i in range(2):
            body = {'model': alias, 'messages': [{'role': 'user', 'content': 'Write a long story about a lighthouse keeper. Run %d.' % i}],
                    'max_tokens': 600, 'min_tokens': 600, 'temperature': 0.7, 'chat_template_kwargs': {'enable_thinking': False}}
            t = time.time(); r = c.post(url, json=body); r.raise_for_status(); r = r.json(); dt = time.time() - t
            res[f'decode{i}'] = {'s': round(dt, 2), 'tok': r.get('usage', {}).get('completion_tokens')}
        words = ' '.join('w%d' % (k % 997) for k in range(7000))
        for i in range(2):
            body = {'model': alias, 'messages': [{'role': 'user', 'content': 'x%d ' % i + words}], 'max_tokens': 1,
                    'chat_template_kwargs': {'enable_thinking': False}}
            t = time.time(); r = c.post(url, json=body); r.raise_for_status(); r = r.json(); dt = time.time() - t
            res[f'prefill{i}'] = {'s': round(dt, 2), 'tok': r.get('usage', {}).get('prompt_tokens')}
    return res


import yaml  # noqa: E402
for model in MODELS:
    sub = Path(f'/kaggle/working/sub_{model}')
    shutil.rmtree(sub, ignore_errors=True); sub.mkdir(parents=True)
    tarfile.open(fileobj=io.BytesIO(base64.b64decode(SUB_B64)), mode='r:gz').extractall(sub)
    for y in sub.rglob('*.yaml'):
        y.write_text(re.sub(r'^(\s*model:\s*).*$', rf'\g<1>{model}', y.read_text(), flags=re.M))
    model_path = Path(f'/kaggle/input/models/google/gemma-4/other/{model}/2')
    if not model_path.exists():
        model_path = Path(glob.glob(f'/kaggle/input/**/{model}/**/config.json', recursive=True)[0]).parent
    ev_cfg = (yaml.safe_load((sub / 'eval_config.yaml').read_text()) or {}).get('evaluation', {})
    MAX_MIN, MAX_CALLS = float(ev_cfg.get('max_time_minutes', 8)), int(ev_cfg.get('max_tool_calls', 100))
    TIMEOUT_S, MAX_TURNS = int(ev_cfg.get('timeout_seconds', 240)), int(ev_cfg.get('max_turns', 200))
    log(event='limits', model=model, max_time_minutes=MAX_MIN, max_tool_calls=MAX_CALLS, timeout_seconds=TIMEOUT_S, max_turns=MAX_TURNS)
    adapters = discover_adapters(str(sub), adapter_extensions=ALLOWED_ADAPTER_EXTENSIONS)
    gpu_count = torch.cuda.device_count()
    tp = 4 if gpu_count >= 4 else (2 if gpu_count >= 2 else 1)
    cfg = VllmConfig(model=str(model_path), port=8000, host='127.0.0.1', tool_call_parser='gemma4', reasoning_parser='gemma4',
                     max_model_len=32768, dtype='bfloat16' if torch.cuda.is_bf16_supported() else 'auto',
                     gpu_memory_utilization=0.90, enable_auto_tool_choice=True, enable_lora=False, max_loras=1,
                     max_lora_rank=128, scheduler_reserve_full_isl=False, tensor_parallel_size=tp,
                     startup_timeout=60 * 20, extra_args=())
    t = time.time()
    server = VllmServer(cfg, adapter_manifest=adapters)
    server.start()
    log(event='vllm_start', model=model, tp=tp, startup_s=round(time.time() - t, 1))
    try:
        log(event='microbench', model=model, **microbench(server.base_url, str(model_path)))
    except Exception as exc:
        try:
            log(event='microbench', model=model, **microbench(server.base_url, model))
        except Exception as exc2:
            log(event='microbench_error', model=model, err=str(exc)[:300], err2=str(exc2)[:300])
    models = server.create_model_registry(aliases=[model], model_prefix='openai/', api_key=os.environ['LOCAL_API_KEY'])
    limits, gen = build_submission_limits()
    res_dir = OUT / f'results_{model}'
    ec = EvalConfig(tasks_path=DATA_DIR / 'tasks.jsonl', snapshots_dir=DATA_DIR / 'snapshots', results_dir=res_dir,
                    submission_dir=sub, models=models, sandbox='subprocess', timeout_seconds=TIMEOUT_S,
                    verification_timeout_seconds=300, max_time_minutes=MAX_MIN, max_tool_calls=MAX_CALLS, max_turns=MAX_TURNS,
                    limits=limits, generation_constraints=gen, adapter_manifest=adapters,
                    context_cache_config=ContextCacheConfig(min_tokens=2048, ttl_seconds=1800, cache_intervals=10),
                    events_compaction_config=EventsCompactionConfig(compaction_interval=15, overlap_size=2,
                                                                    token_threshold=14336, event_retention_size=5),
                    graph_dir=GRAPH_DIR, embeddings_dir=EMB_DIR, wheels_dir=DATA_DIR / 'wheels', verbose=False)
    ev = Evaluator(ec)
    phase1 = {}
    orig = ev._run_agent_sandbox

    async def timed(task, *a, **kw):
        t1 = time.time()
        try:
            return await orig(task, *a, **kw)
        finally:
            phase1[task.instance_id] = time.time() - t1
    ev._run_agent_sandbox = timed
    broken = 0
    for i, tid in enumerate(TASK_IDS, 1):
        if time.time() - T0 > MAX_HOURS * 3600:
            log(event='stop_time', model=model, done=i - 1); break
        t1 = time.time()
        try:
            r = run_sync(lambda: ev.evaluate_task(task=tasks[tid], task_index=i, total_tasks=len(TASK_IDS)))
            hs = helper_stats(res_dir / 'traces' / f'trace_{tid}.json')
            for sub_dir, name, text in (('patches', f'{tid}.patch', r.agent_patch), ('test_outputs', f'{tid}.log', r.test_output)):
                (res_dir / sub_dir).mkdir(parents=True, exist_ok=True)   # for the local run summary (scripts/v31b/kaggle_to_results.py)
                (res_dir / sub_dir / name).write_text(text or '')
            log(event='task', model=model, task=tid, resolved=r.resolved, wall_s=round(time.time() - t1, 1),
                phase1_s=round(phase1.get(tid, -1), 1), agent_s=round(r.duration_seconds or -1, 1),
                tool_calls=r.tool_calls, llm_calls=getattr(r, 'total_llm_calls', None),
                patch=len(r.agent_patch or ''), test_exit_code=r.test_exit_code, error=(r.error or '')[:200], **hs)
            broken += hs['helper_fail'] > 0
        except Exception as exc:
            log(event='task_error', model=model, task=tid, wall_s=round(time.time() - t1, 1), err=repr(exc)[:300])
        if i == ABORT_N and broken >= 3:
            log(event='abort_helpers_broken', model=model, broken=broken, of=ABORT_N); break
    try:
        lp = getattr(server, 'log_path', None)
        if lp and Path(lp).exists():
            shutil.copy(lp, OUT / f'vllm_{model}.log')
    except Exception:
        pass
    server.stop()
    time.sleep(20)
log(event='done', total_s=round(time.time() - T0, 1))
