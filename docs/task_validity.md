# Task validity: which of the 129 tasks can be graded at all

Verified 2026-11-16. A task counts as **gradeable** when, under the official swegemma grader, the task's own
reference (gold) patch passes the hidden tests and an empty patch fails them. Gradeable means a correct fix
can earn a PASS. It does not mean a Gemma model can find that fix.

## Result

| verdict | tasks | meaning |
|---|---|---|
| **A**: gradeable in the stock official sandbox | 46 | gold passes twice and empty fails, with `swebench-sandbox:official` and `competition_data/wheels` as shipped |
| **A\***: stock only | 1 | `fastapi_14851`: the empty patch fails only because stock Starlette 1.6.0 breaks it; with correct deps it passes |
| **B**: gradeable with corrected dependencies | 59 | same official grader, but `wheels/` holds the versions the task's repo actually needs |
| **B2**: gradeable with Pygments from the task's era | 7 | rich tasks whose expected render output depends on the Pygments version |
| **C**: not gradeable under the official grader | 16 | fails for every competitor (reasons below) |

- **Stock official sandbox:** 47 tasks (A + A\*). This is exactly `task_lists/valid47.txt`.
- **Correct dependencies:** 112 tasks (A + B + B2), listed in `task_lists/gradeable_correct_deps.txt`.
- **Never gradeable:** 16 tasks, listed in `task_lists/not_gradeable.txt`.
- **Per task:** `task_lists/task_validity.csv` has every run's outcome and the failure reason.

| repo | total | A/A\* | B | B2 | C |
|---|---|---|---|---|---|
| fastapi/fastapi | 67 | 9 | 52 | 0 | 6 |
| Textualize/rich | 48 | 38 | 1 | 7 | 2 |
| psf/requests | 13 | 0 | 5 | 0 | 8 |
| encode/httpx | 1 | 0 | 1 | 0 | 0 |

### Why the local stock sandbox loses 65 gradeable tasks (B and B2)
- **Starlette too new:** `competition_data/wheels/` ships 56 Starlette versions, but the harness keeps only the
  newest of each package (`_deduplicate_wheels`). Every task gets Starlette 1.6.0, and older fastapi then fails
  with `Router.__init__() got an unexpected keyword argument 'on_startup'`.
- **Test packages missing:** `inline_snapshot` and `dirty_equals` aren't in `wheels/` at all.
- **`pytest_httpbin` never installed:** it's on the harness's hard-coded skip list, and requests tests need its
  `httpbin` fixture.
- **httpx shadowed:** the installed httpx wheel is loaded instead of the snapshot's code (`httpx_3672`).
- **Wrong Pygments:** rich render tests expect output from the Pygments version that was current when the task
  was created. Seven tasks pass with 2.15.1, 2.16.1, 2.18.0 or 2.19.x and fail with 2.20 or 2.21.

### Why the 16 C tasks can't be graded by anyone
- **8 requests tasks: offline sandbox.** The harness runs containers with `network_mode='none'`. Then the
  `TestTimeout` connect tests get "network unreachable" instead of a timeout. `requests_6589` and
  `requests_6629` also fail `test_redirecting_to_bad_url`, and `requests_6757` also fails two TLS tests because
  the repo's bundled test certificates have expired.
- **3 fastapi tasks: async tests switched off.** Tasks 15745, 15763 and 15785 have async tests that need the anyio
  plugin, but the harness always runs `pytest -p no:anyio`.
- **2 tasks: required test skipped.** `rich_3486` (skipif Python >= 3.11) and `fastapi_14186` (pydantic v1 test).
  The harness requires that test to pass, and a skipped test doesn't count.
- **1 task: Python 3.13 message change.** `rich_3472`: an existing test expects the pre-3.13 `AttributeError` text.
- **2 tasks: empty patch passes.** `fastapi_14077` and `fastapi_14873` pass their hidden tests with no fix.

None of these depend on dependency versions. They come from the official harness code or the Python 3.13 image.
That holds on the scorer too, assuming it runs the same harness.

## Open question: what the scorer sees
The scorer runs the same harness code. If its wheel cache matches the public `wheels/`, it has the same gaps, and
only about the 47 A tasks can be won there; the B tasks would score 0 for everyone. If its cache has the right
versions per task, up to 112 tasks count. The public files don't tell which.

## Method
1. **Stock official runs:** `.venv` swegemma 0.2.11, `swebench-sandbox:official`, all 129 tasks. Gold patch ×2
   (`scripts/task_validity/gold_check.py` swaps the agent for `task.patch`), plus empty ×1 (`--skip-agent-patch`).
   No task gave different results across the two gold runs. The results match the earlier official runs in
   `../gemma-4-developer-agent/results/off_gold` and `off_empty` on all 129 tasks.
2. **Official grader with corrected dependencies:** the custom harness in `../gemma-4-developer-agent` built 64
   per-repo dependency images (`swegemma-env:*`). For each image, its exact `pip freeze` versions were turned into
   wheels and given to the unmodified official grader as that group's `wheels/` folder (`build_envs.py`). For
   requests, the image variant `swebench-sandbox:official-httpbin` adds `pytest_httpbin`
   (`Dockerfile.httpbin`). Gold ×2 and empty ×1 again (`run_all.sh`). This agreed with the custom harness's own
   check on 127 of 129 tasks; the two differences are the required-test-skipped cases above.
3. **Follow-ups on the remaining failures** (`variant.sh`): Pygments 2.15.1 to 2.20.0, markdown-it-py 2.2.0 and
   3.0.0, attrs 22.2.0 to 24.2.0, and werkzeug 2.3.8. Every rescued task was re-checked with an empty patch.

**Harness gotcha:** the harness caches unpacked wheels in `$TMPDIR/swegemma_sp_cache_v8/sp_base.tar`, keyed by name
only. The first run on a machine decides the packages for every later run, whatever `wheels/` folder those runs
use. Each verification run therefore got its own `TMPDIR`.

**Raw outputs:** `results/task_validity/` (`runs/` holds the stock and corrected-dependency runs, `variants/` the
follow-ups, `env_freezes/` the package lists).

## All 129 tasks
Columns: P = pass, F = fail. Gold has two letters, one per run.

| task | repo | created | verdict | stock gold×2 / empty | correct-deps gold×2 / empty | why / note |
|---|---|---|---|---|---|---|
| `rich_2725` | rich | 2024-07-01 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_2943` | rich | 2024-07-01 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3006` | rich | 2023-07-29 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3043` | rich | 2023-07-29 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3052` | rich | 2024-07-01 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3061` | rich | 2023-07-29 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3063` | rich | 2023-07-29 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3067` | rich | 2023-07-31 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3105` | rich | 2023-11-07 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3180` | rich | 2023-11-14 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3278` | rich | 2024-07-01 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3454` | rich | 2024-08-26 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3470` | rich | 2024-08-26 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3471` | rich | 2024-08-26 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3480` | rich | 2024-09-06 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3506` | rich | 2024-09-28 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3518` | rich | 2024-10-04 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3521` | rich | 2024-10-04 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3535` | rich | 2024-10-22 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3675` | rich | 2025-03-28 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3676` | rich | 2025-03-28 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3718` | rich | 2025-06-24 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3772` | rich | 2025-06-19 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3777` | rich | 2025-06-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3882` | rich | 2026-01-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3894` | rich | 2026-01-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3905` | rich | 2026-01-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3930` | rich | 2026-01-22 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3934` | rich | 2026-01-22 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3935` | rich | 2026-01-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3938` | rich | 2026-01-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3942` | rich | 2026-01-24 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3944` | rich | 2026-01-24 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_3953` | rich | 2026-02-01 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_4006` | rich | 2026-02-19 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_4075` | rich | 2026-04-11 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_4076` | rich | 2026-04-12 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `rich_4077` | rich | 2026-04-12 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_14258` | fastapi | 2026-02-10 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_14372` | fastapi | 2025-11-19 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_14986` | fastapi | 2026-02-24 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_15280` | fastapi | 2026-04-01 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_15588` | fastapi | 2026-05-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_15589` | fastapi | 2026-05-23 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_15661` | fastapi | 2026-05-31 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_15800` | fastapi | 2026-06-20 | A: gradeable in stock official sandbox | PP / F | PP / F |  |
| `fastapi_14851` | fastapi | 2026-02-06 | A*: stock only (empty passes with correct deps) | PP / F | PP / P | fails empty only because stock starlette 1.6.0 breaks it; with correct deps the empty patch passes |
| `rich_3468` | rich | 2024-08-26 | B: gradeable only with corrected deps | PP / P | PP / F | empty patch also passes |
| `httpx_3672` | httpx | 2025-09-19 | B: gradeable only with corrected deps | FF / F | PP / F | installed httpx shadows the snapshot's httpx |
| `fastapi_11194` | fastapi | 2025-09-20 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_11355` | fastapi | 2025-12-04 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_12942` | fastapi | 2025-10-08 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: dirty_equals |
| `fastapi_13207` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_13537` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_13713` | fastapi | 2025-09-20 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_13786` | fastapi | 2025-11-24 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_13920` | fastapi | 2026-02-05 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14099` | fastapi | 2025-09-29 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14246` | fastapi | 2025-10-29 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14262` | fastapi | 2025-11-03 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14266` | fastapi | 2025-10-31 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14297` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14301` | fastapi | 2025-11-08 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14303` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: dirty_equals |
| `fastapi_14306` | fastapi | 2025-12-06 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14349` | fastapi | 2025-11-13 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14356` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14360` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: dirty_equals |
| `fastapi_14361` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14371` | fastapi | 2025-12-12 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: dirty_equals |
| `fastapi_14419` | fastapi | 2025-11-30 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14430` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14448` | fastapi | 2025-12-04 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14455` | fastapi | 2025-12-04 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14458` | fastapi | 2025-12-05 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14459` | fastapi | 2025-12-04 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14463` | fastapi | 2026-02-04 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14479` | fastapi | 2026-02-04 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14482` | fastapi | 2025-12-10 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14485` | fastapi | 2025-12-10 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14487` | fastapi | 2025-12-10 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14492` | fastapi | 2026-02-04 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14512` | fastapi | 2025-12-12 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14583` | fastapi | 2025-12-21 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14605` | fastapi | 2025-12-26 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14609` | fastapi | 2025-12-27 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14616` | fastapi | 2026-02-05 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14786` | fastapi | 2026-02-04 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14791` | fastapi | 2026-02-04 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14794` | fastapi | 2026-02-05 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_14953` | fastapi | 2026-02-21 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14962` | fastapi | 2026-02-22 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14964` | fastapi | 2026-02-22 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_14978` | fastapi | 2026-02-23 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_15023` | fastapi | 2026-02-27 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_15030` | fastapi | 2026-03-01 | B: gradeable only with corrected deps | FF / F | PP / F | missing module: inline_snapshot |
| `fastapi_5077` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_5624` | fastapi | 2025-11-30 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_9425` | fastapi | 2025-09-20 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_9555` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `fastapi_9753` | fastapi | 2025-12-02 | B: gradeable only with corrected deps | FF / F | PP / F | starlette too new (newest wheel always picked) |
| `requests_6644` | requests | 2024-02-23 | B: gradeable only with corrected deps | FF / F | PP / F | 1 failing: tests/test_adapters.py::test_request_url_trims_leading_path_separators; AssertionError: assert '/v:h' == '//v:h' |
| `requests_7205` | requests | 2026-02-13 | B: gradeable only with corrected deps | FF / F | PP / F | 4 failing: tests/test_utils.py::test__parse_content_type_header[multipart/form-data;; AssertionError: assert ('multipart/f...ething_else'}) == ('multipart/f...q |
| `requests_7309` | requests | 2026-03-30 | B: gradeable only with corrected deps | PP / P | PP / F | empty patch also passes |
| `requests_7315` | requests | 2026-05-10 | B: gradeable only with corrected deps | PP / P | PP / F | empty patch also passes |
| `requests_7427` | requests | 2026-05-11 | B: gradeable only with corrected deps | PP / P | PP / F | empty patch also passes |
| `rich_3064` | rich | 2023-07-29 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.15.1: gold P, empty F (2.16+ changes markdown code-block colours) |
| `rich_3130` | rich | 2023-09-17 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.15.1: gold P, empty F |
| `rich_3296` | rich | 2024-07-01 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.18.0: gold P, empty F |
| `rich_3469` | rich | 2024-08-26 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.16.1-2.18.0: gold P, empty F |
| `rich_3782` | rich | 2025-06-23 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.19.1-2.19.2: gold P, empty F |
| `rich_4070` | rich | 2026-04-11 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.19.1-2.19.2: gold P, empty F |
| `rich_4079` | rich | 2026-04-12 | B2: gradeable with era Pygments | FF / F | FF / F | Pygments 2.19.1-2.20.0: gold P, empty F |
| `rich_3472` | rich | 2024-08-26 | C: not gradeable (Python 3.13) | FF / F | FF / F | existing test_attrs_broken_310 expects the pre-3.13 AttributeError text; no dependency fixes it |
| `rich_3486` | rich | 2024-09-11 | C: not gradeable (Python 3.13) | FF / F | FF / F | required test is skipif(Python >= 3.11), so it can never pass in the 3.13 sandbox |
| `fastapi_14077` | fastapi | 2025-09-16 | C: empty patch also passes | FF / F | PP / P | with correct deps the hidden tests pass without any fix |
| `fastapi_14186` | fastapi | 2025-10-20 | C: not gradeable (required test skipped) | FF / F | FF / F | required test test_model_description_escaped_with_formfeed is skipped in the sandbox (pydantic v1 test) |
| `fastapi_14873` | fastapi | 2026-02-09 | C: empty patch also passes | PP / P | PP / P | hidden tests pass without any fix in both environments |
| `fastapi_15745` | fastapi | 2026-06-14 | C: not gradeable (harness -p no:anyio) | FF / F | FF / F | 3 async tests need the anyio pytest plugin; the harness always runs pytest -p no:anyio |
| `fastapi_15763` | fastapi | 2026-06-15 | C: not gradeable (harness -p no:anyio) | FF / F | FF / F | same 3 async tests; harness runs pytest -p no:anyio |
| `fastapi_15785` | fastapi | 2026-06-18 | C: not gradeable (harness -p no:anyio) | FF / F | FF / F | same 3 async tests; harness runs pytest -p no:anyio |
| `requests_6589` | requests | 2024-02-23 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none; plus test_redirecting_to_bad_url (DID NOT RAISE InvalidURL) |
| `requests_6592` | requests | 2023-12-16 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none (also needs werkzeug<3 for its httpbin; with werkzeug 2.3.8 on |
| `requests_6629` | requests | 2024-02-22 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none; plus test_redirecting_to_bad_url |
| `requests_6757` | requests | 2024-07-30 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none; plus 2 TLS tests whose bundled test certificates have expired |
| `requests_7328` | requests | 2026-04-05 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none |
| `requests_7433` | requests | 2026-05-12 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none |
| `requests_7502` | requests | 2026-06-08 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none |
| `requests_7505` | requests | 2026-06-09 | C: not gradeable (offline sandbox) | FF / F | FF / F | 4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none |
