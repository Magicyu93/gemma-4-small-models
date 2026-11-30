# Sandbox environment setup, wheel selection, and the verify.py import-path bug

Investigated 2026-11-17, starting from `fastapi_5077` in the `v6_e4b_all129` run: the agent's `verify`
skill printed `VERIFY RESULT: PASS`, but the hidden test failed. Harness: swegemma 0.2.11 (stock, from the
wheelhouse), image `swebench-sandbox:official`, `competition_data/` as shipped.

## TL;DR

1. **verify.py tested the wrong code (fixed 2026-11-17).** The sandbox has a newer fastapi (0.141.1) in
   site-packages next to the repo in `/workspace`. In the agent's container, `/workspace/pytest.ini` says
   `--import-mode=importlib`, and with `PYTHONSAFEPATH=1` that loads the site-packages copy. The grader
   also uses `PYTHONSAFEPATH=1`, but first rewrites `pytest.ini` without `importlib`, so pytest's default
   `prepend` mode puts `/workspace` first. verify.py copied the grader's flags but not its import mode, so its
   "3 passed" never ran the agent's edit. Fixed in both v6 copies by running pytest exactly like the grader
   (see "The verify.py fix").
2. **No patch can pass this task in the stock sandbox.** Every task gets Starlette 1.6.0, the newest wheel.
   This repo needs `starlette>=0.40.0,<0.51.0`, so `FastAPI()` crashes with
   `Router.__init__() got an unexpected keyword argument 'on_startup'`. The gold patch fails the same way
   (class B in `docs/task_validity.md`). This is a harness/host problem and only affects local runs (see
   "Host statements").
3. **The agent's patch was incomplete anyway.** It used `inspect.unwrap()` in `get_typed_signature` but not in
   `get_typed_return_annotation`. In the task's own env image (`swegemma-env:fastapi-adde7c6d15a917c6`,
   Starlette 0.50.0): gold passes; agent fails with `PydanticUserError ... ForwardRef('ForwardRefModel') is not
   fully defined`; no patch fails with an assertion error.

## Container setup, step by step

Agent container A: `swegemma/harness/agent_runner.py:553-586`. Grading container B (a fresh container):
`swegemma/harness/verification.py:384-428`. Both run the same steps. Paths below are under
`harness_reference/swegemma-0.2.11/swegemma/` (identical to the installed `.venv` copy).

| # | step | code | effect |
|---|---|---|---|
| 1 | start container | `sandbox/docker.py:671` | `containers.run(image, "sleep infinity")`. The bare image has no fastapi or Starlette |
| 2 | `setup_container_wheels` | `harness/container_setup.py:393` | no-op for Docker (returns at :407). `/wheels` is never created |
| 3 | `extract_snapshot` | `container_setup.py:416` | repo snapshot → `/workspace` (fastapi 0.123.4 here) |
| 4 | `install_editable_package` | `container_setup.py:506` | `pip install ... -e /workspace 2>/dev/null \|\| true`. Leaves `fastapi-0.123.4.dist-info` and `_editable_impl_fastapi.pth` (= `/workspace`, added at the **end** of `sys.path`), next to the unpacked 0.141.1. Run by hand after setup, pip reports `uninstall-no-record-file` for 0.141.1 |
| 5 | `install_test_dependencies` → `_ensure_container_site_packages` | `container_setup.py:520` → `:318` | unpacks **every wheel < 20 MB** from `competition_data/wheels/` into `/usr/local/lib/python3.13/site-packages`, whatever the task. `_deduplicate_wheels` (`:107`) keeps the **highest version per package**. This is where fastapi 0.141.1 and Starlette 1.6.0 come from |
| 5b | sandbox `setup.py --fast-path` | `competition_data/sandbox/setup.py:290` | writes `site-packages/workspace_paths.pth` = `/workspace` + its subdirectories |
| 6 | `setup_workspace_test_config` | `container_setup.py:864` | harness `pytest.ini` / `conftest.py` |
| 7 | `setup_baseline_commit` | `container_setup.py:575` | git baseline for the diff |

### Where `sandbox/setup.py` comes from

- Host file: `competition_data/sandbox/setup.py` (from the competition zip, unchanged). The image has no `/sandbox`.
- Located by `resolve_sandbox_setup_script` (`container_setup.py:21-49`): `<dir of tasks.jsonl>/sandbox/setup.py`
  comes first (`:30`); Kaggle paths such as `/kaggle/input/competition-data/sandbox/setup.py` are later candidates.
- Copied to `/tmp/setup.py` (`:535`), run as `python3 /tmp/setup.py --fast-path <repo>` (`:549-550`), deleted
  afterwards (`:571-572`).

### setup.py scans pyproject.toml but doesn't resolve versions

Running setup.py's own functions on this task's `pyproject.toml`:

```
pyproject says:          starlette>=0.40.0,<0.51.0, pydantic>=1.7.4,...,<3.0.0, ...
collect_from_pyproject:  starlette, pydantic, typing-extensions, ...   (names only)
picked wheel:            starlette -> starlette-1.6.0-py3-none-any.whl
```

- `collect_from_pyproject` (`setup.py:133`) reads `dependencies` and `optional-dependencies`.
- `clean_requirement_line` (`setup.py:122`): "Removes ... version constraints". `re.split(r"[=<>!~]", line)[0]`.
- `deduplicate_wheels` (`setup.py:91`): "Selects the highest version wheel per normalized distribution name".
- The pip install (`setup.py:376-387`) gets explicit wheel files, so pip never sees the range.
  `install_editable_package` (`setup.py:193`) uses `--no-deps`.
- All of that is the **slow path** (`setup.py:362-390`). swegemma always passes `--fast-path`, which returns at
  line 361 after writing the `.pth` file.

`competition_data/wheels/` has 124 wheels. Starlette has 56 versions (0.19.0–1.6.0, including the needed
0.50.0); everything else has 1–5. No code path in swegemma, adk-submission, adk-eval-core or setup.py picks a
version per task. A constraint-aware install would be `pip install --no-index --find-links=/wheels -e /workspace`
**without** `--no-deps`. That's roughly how the corrected-deps runs in `docs/task_validity.md` were built.

## Why verify.py and the grader loaded different copies

A `.pth` file adds its paths to the **end** of `sys.path`, after site-packages. Both containers start with:

```
plain python, cwd=/workspace:
  ['', ..., site-packages, '/workspace', '/workspace/fastapi', ...]   '' = current directory, first -> repo copy wins
PYTHONSAFEPATH=1:
  [..., site-packages, '/workspace', ...]                             no '' -> site-packages fastapi 0.141.1 wins
```

The grader runs `cd /workspace && PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 python3 -s -m pytest <tests> ...`
(`verification.py:629`), the same mode as verify.py. What differs is `pytest.ini`:

| container | `/workspace/pytest.ini` addopts | pytest import mode | `sys.path` inside pytest | `fastapi.__file__` |
|---|---|---|---|---|
| A, agent (written by sandbox setup.py, committed in the baseline) | `--import-mode=importlib -p no:anyio` | importlib: never touches `sys.path` | `[..., site-packages, '/workspace', ...]` | site-packages 0.141.1 |
| B, grading (rewritten by `setup_workspace_test_config(overwrite=True)`, `verification.py:610`, just before the tests) | `-p no:anyio` | prepend (default): puts the package root first (`_pytest/pathlib.py:591`) | `['/workspace', ..., site-packages, ...]` | `/workspace` |

So in A, under the grader's flags, `tests/test_ws_dependencies.py` gives "3 passed" (site-packages fastapi);
in B it gives a collection error (`on_startup`). The editable install isn't the cause: both containers have
`_editable_impl_fastapi.pth` and `fastapi-0.123.4.dist-info`, which add `/workspace` only at the end.

The same can happen to any repo that also ships as a wheel in `competition_data/wheels/` (fastapi, requests,
httpx, rich). For src-layout repos (requests) the grader itself loads the installed copy, because prepend
mode adds `/workspace`, not `/workspace/src`.

### The model's own test runs in container A

| command the model runs | fastapi loaded |
|---|---|
| `pytest tests/...` (bare console script) | **site-packages 0.141.1** (sys.path[0] is `/usr/local/bin`, importlib mode adds nothing) |
| `python -m pytest ...` / `python3 -m pytest ...` | `/workspace` (current directory first) |
| `python -c "import fastapi"` from `/workspace` | `/workspace` |

`prompts/system.md:16` already tells the model to use `python -m pytest`, but in fastapi_5077 it ran bare
`pytest`. Making that rule stronger in the prompt ("never bare `pytest`: it tests the installed package") is
an option; not done yet.

## The verify.py fix

`submissions/v6_e4b/skills/verify/scripts/verify.py` (copied unchanged to `v6_e2b`; v4/v5 keep the old one):
- pytest runs exactly as the grader runs it: `PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 python3 -s -m pytest` with
  `--import-mode=prepend` added to `PYTEST_FLAGS` (a command-line option overrides `pytest.ini`'s addopts).
- The import check runs `PYTHONPATH=/workspace PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 python3 -s -c 'import <mod>'`
  (`/workspace` first, as prepend mode puts it) and prints a note if the module still loads from outside
  `/workspace`.

Tested in real agent containers (stock setup):

| case | old verify.py | new verify.py |
|---|---|---|
| fastapi_5077 + v6 agent patch | PASS, "3 passed" (site-packages fastapi) | PASS, "also failed before your change (ignored)" (correct: these tests can't run with Starlette 1.6.0) |
| fastapi_15661 + gold | PASS | PASS |
| fastapi_15661 + a deliberately broken edit (`raise` in `get_typed_signature`) | **PASS**, "3 passed" | **FAIL**, "fail with your change but not before it", `RuntimeError: deliberately broken` |
| rich_3718 + gold | PASS, 11 passed | PASS, 11 passed |

## What we can and can't control

- Prompts and skills run only in container A. Grading runs in a fresh container B, set up by the harness;
  **only the patch** reaches it.
- `strip_protected_files_from_patch` (`verification.py:88`) removes changes to test files, `conftest.py`,
  `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`, `sitecustomize.py` and `*.pth`. A patch can't pin
  dependencies or change the import path.
- Patching repo source to work with Starlette 1.6 would be working around the grader's environment, not a
  real fix. Don't.

What we can do:
1. **Fix verify.py:** done, see "The verify.py fix".
2. Tell the model, in the prompt or the verify output, that collection errors such as `on_startup` come from
   the environment and aren't something to fix.
3. Nudge the model toward complete fixes: "after fixing one function, grep for sibling functions with the same
   pattern" (the miss in this task).

## Kaggle discussion (checked 2026-11-17, 396 threads)

Both problems are known on the forum.

Newest-wheel selection / Starlette 1.6.0:
- [747248](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/747248) "fastapi tasks can't pass
  even with the gold patch" (15 votes): the same `_deduplicate_wheels` analysis; "No dependencies are resolved per
  task"; gold 43/129 on the public setup.
- [749114](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/749114): asks whether the scorer
  pins versions per task or uses per-task images. **No host reply.**
- [745980](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/745980),
  [744259](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/744259): 38 of 67 fastapi snapshots
  need `<0.51.0`.
- [755554](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/755554): same mechanism with
  pydantic 1.10.15 vs 2.13.4.

Missing test packages:
- [745775](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/745775) "Missing FastAPI test
  dependencies in the evaluation sandbox" (8 votes, no host reply): `inline_snapshot` / `dirty_equals` missing,
  35 tasks affected. One commenter built the full test-dependency closure for fastapi/requests/rich and lists
  what had to be added: inline-snapshot (+asttokens, executing), dirty-equals, python-multipart,
  pytest-httpbin (+httpbin), PyJWT, pwdlib, email-validator, uvicorn[standard], trustme, PySocks, attrs, … Another
  confirms the Pygments effect (rich_3296 passes with 2.17.2, fails with 2.13.0 and 2.21.0). Zbigniew Kirchner
  published the missing wheels as a dataset
  ([gemma-4-agent-local-eval-wheels](https://www.kaggle.com/datasets/zbigniewkirchner/gemma-4-agent-local-eval-wheels))
  and reports fastapi gold 10/67 → 66/67. Our corrected-deps run gives 10 → 63; the 3-task gap is
  fastapi_15745/15763/15785, which fail under the official grader's `-p no:anyio`, so their sandbox probably
  doesn't apply that flag.

Installed copy hides the repo's code:
- [752672](https://www.kaggle.com/competitions/gemma-4-developer-agent/discussion/752672): with
  `PYTHONSAFEPATH=1 ... python3 -s -m pytest` the test loaded the installed requests and rich (notebook
  subprocess sandbox). No host reply.
- 747248, "second effect": repo releases in `wheels/` come before the `.pth` entry for `/workspace`, e.g.
  `httpx_3672`. requests_7309/7315/7427 pass with an empty patch only because of this.

Host statements (Ryan Holbrook, staff):
- "The private Docker sandbox uses the same base image but installs a different set of dependencies because the
  test issues come from a different set of repos." (742882, 09-27)
- "The tasks in the test set have been more rigorously filtered. I can confirm that a submission with 'gold
  patches' validates at 100%." (744259, 09-29)
- "It's the same sandbox but different wheels." / "You can rely on the package under test (and its pre-cached
  test dependencies) being importable in-place in both the agent sandbox and the verification sandbox."
  (748428, 10-12)
- "None of the repos in the training tasks are present in the test set ... every task in the test set is
  solvable and validates at 100% with a 'gold patch' submission." (747248, 10-09)

Takeaways:
- The Starlette problem is local-only. Judge local runs on valid47 / the 112 corrected-deps tasks, not all 129.
- The old verify.py could also have misled the model in scoring: if the private wheels include a released copy of
  a repo under test (the public wheels do for all four public repos), importlib mode would load it. The fixed
  verify.py imports the way the grader does, so it's correct either way.

## Does turning on the setup.py slow path help? No (tested 2026-11-17)

Runtime wrapper around the official harness (installed files unchanged), applied to both containers:
`install_test_dependencies(..., fast_path=False)`, plus `setup_container_wheels` really copying the wheels to
`/wheels` (stock skips that for Docker, so the slow path finds 0 wheels).

- fastapi_5077: setup.py installs the 11 **newest** wheels by exact filename (`starlette-1.6.0`,
  `pydantic-2.13.4`, ...). Starlette stays 1.6.0, and site-packages fastapi 0.141.1 stays.
- Gold patch on all 129 tasks: **52 resolved, the same 52 as the stock harness**, with none gained and none lost.
  Corrected dependencies give 108 (112 with the Pygments fixes).

The slow path removes the version ranges and can't add wheels that aren't shipped (`inline_snapshot`,
`dirty_equals`) or choose an older Pygments.

## Group folders from the shipped wheels only (tested 2026-11-17)

Folders made only of symlinks to the 124 wheels in `competition_data/wheels/`: the repo's own wheel left out, and
for packages shipped in several versions, the group's version if shipped, otherwise the closest shipped version
below it. The 64 groups collapse into 15 distinct folders (the shipped wheels differ mainly in Starlette
0.47.3–1.6.0). Gold patch, official grader, requests on `official-httpbin`:

| setup | gold resolved |
|---|---|
| stock | 52 |
| shipped-wheel folders | **68** (+18 Starlette tasks, +httpx_3672; −3 requests tasks that passed in stock only because the installed requests was being tested) |
| corrected dependencies (converted wheels from the env images) | 108 (112 with the Pygments fixes) |

The other 40 need packages or versions that aren't shipped: `inline_snapshot` (20 tasks), `dirty_equals` (4),
`python-multipart` (11 Starlette tasks still fail on `Form data requires "python-multipart"`), `httpbin` +
`pytest-httpbin` (requests), older Pygments (7 rich tasks).

## Corrected local environment: built and validated (2026-11-17)

**Shipped wheels redistributed into folders, plus 18 extra wheels added only where a gold failure showed they were
needed.** The harness code is untouched. Run with `scripts/eval_fixed.sh` (same arguments as `eval.sh`).

| file | role |
|---|---|
| `local_env/extra_wheels/` | the 18 added wheels (5.8 MB, copied from the env-image wheelcache) |
| `local_env/extras.json` | why each extra package is there, per-task version overrides (Pygments for 7 rich tasks), image per repo (requests → `official-httpbin`) |
| `local_env/task_groups.json` | task → dependency group (from `../gemma-4-developer-agent/harness/gold_validation.jsonl`) |
| `scripts/local_env/build_envs.py` | builds `local_env/envs/` (129 tasks → 22 folders + `manifest.json`); rerun after changing extras |
| `scripts/local_env/run_folders.py` | runs the stock `swegemma eval` per folder (own `TMPDIR` each, shared concurrency cap), merges into one results dir; `--mode agent\|gold\|empty`; rerun skips complete folders |
| `scripts/eval_fixed.sh` | wrapper with `eval.sh`'s checks and budget flags; `MODE=gold\|empty` for checks; converts traces for the viewer |

How a folder is filled (per task's group, from `results/task_validity/env_freezes/<group>.txt`): leave out the repo's
own package; take the group's version of each shipped package if shipped, otherwise the closest shipped version
below it; only wheels the harness accepts on Python 3.13 (a `cp312` SQLAlchemy wheel was silently skipped and lost
SQLAlchemy entirely); extra wheels only for packages the group lists or a task override names.

Rounds (gold patch on all 129, official grader; results in `results/envcheck/`):

| round | added | gold resolved | of the 113 that should pass |
|---|---|---|---|
| shipped wheels only | — | 68 | — |
| r1 | inline_snapshot, asttokens, executing, dirty_equals, python-multipart, httpbin, Pygments 2.15.1/2.18.0/2.19.1 | 108 | 106 |
| r2 | blinker, ujson; py3.13 wheel filter in the builder | 109 | 107 |
| r3 | brotlicffi, cffi, six, decorator (httpbin's unguarded imports), orjson | **115** | **113** |

Empty patch on the r3 folders (`results/envcheck/r3_empty`): only fastapi_14077, fastapi_14851, fastapi_14873 pass,
exactly as in `task_validity.csv`. requests_7309/7315/7427 no longer pass empty (nothing hides the repo now). The
112 tasks with gold pass + empty fail are **identical to `task_lists/gradeable_correct_deps.txt`**.

Agent container check (fastapi_5077): Starlette 0.50.0, inline-snapshot / dirty-equals / python-multipart present,
fastapi only as `/workspace` 0.123.4 (no site-packages copy), and `tests/test_ws_dependencies.py` really runs
(3 passed).

Not added, because no graded test needed them: flasgger, gevent, bugsnag (optional httpbin imports), greenlet,
pycparser, and the rest of the full test-suite list in discussion 745775 (PyJWT, pwdlib, email-validator, …). Some
existing test files outside the graded ones may still fail to collect in the agent's own runs; add those only if
traces show the model being misled by them.

## Earlier plan: per-group data folders from the full converted wheel sets (superseded)

swegemma takes the wheels from `<folder of --tasks>/wheels` (`resolve_wheels_dir`, `container_setup.py:61`;
`EvalConfig.wheels_dir` has no CLI flag) and `sandbox/setup.py` from the same folder (`:30`), and keeps the
newest version of each package. A folder whose `wheels/` holds exactly one version per package, the one its
tasks need, fixes both containers with no code changes:

```
local_env/envs/<group>/
├── tasks.jsonl     the group's task lines, unchanged
├── wheels/         exact versions from results/task_validity/env_freezes/<group>.txt, minus the repo's own package
└── sandbox -> competition_data/sandbox
```

- 64 groups (fastapi 34, rich 21, requests 8, httpx 1; 33 have one task, the largest has 16). fastapi_5077 is
  in `fastapi-adde7c6d15a917c6` (16 tasks: starlette 0.50.0, pydantic 2.14.3, inline-snapshot, dirty-equals).
- Run with the stock command and `--tasks local_env/envs/<group>/tasks.jsonl`, one `TMPDIR` per group (the
  wheel tar cache `$TMPDIR/swegemma_sp_cache_v8/sp_base.tar` is keyed by name only), requests groups on
  `swebench-sandbox:official-httpbin`. A new `scripts/eval_fixed.sh` would loop over the groups and merge the
  results; `eval.sh` stays as the stock mode.
- Inputs: `scripts/task_validity/build_envs.py`, the package lists in `results/task_validity/env_freezes/`, and
  the 394 converted wheels, which are still only in an old session scratchpad
  (a temporary scratch folder)
  and must be moved somewhere durable.
- Leaving out the repo's own package means no shadow copy exists locally, so a bug like the old verify.py one
  wouldn't show. Keep an occasional stock run with `eval.sh`.

## Reproduction

Scratchpad files from this investigation (temporary, may be gone):
- `diag_5077.py`: wraps `swegemma eval`, runs a diagnostic command inside container A (after setup, before the
  agent) or container B (before the patch is applied). `DIAG_MODE=B AGENT_PATCH=<patch>` replays a patch;
  `DIAG_CMD` overrides the diagnostic.
- Env-image check: extract `competition_data/snapshots/fastapi_5077.tgz`, mount it into
  `swegemma-env:fastapi-adde7c6d15a917c6`, write a `pytest.ini` that ignores DeprecationWarning (the repo's own
  config turns warnings into errors), apply patch + `test_patch`, run
  `pytest tests/test_wrapped_method_forward_reference.py`.
