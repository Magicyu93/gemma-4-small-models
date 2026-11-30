# RL + LoRA pipeline for Gemma 4 E4B: plan (written 2026-11-19)

Deadline: **2026-12-02 23:59 UTC** (13 days). About one scored submission per day; two final selections.

## 0. Facts that shape the plan

| fact | source | consequence |
|---|---|---|
| Hidden test is ~120 tasks (58 public / ~60 private) from **private repos; none of fastapi/rich/requests/httpx** | host, Kaggle discussions 743506, 746008, 747248 | Training on our 129 tasks teaches repo trivia. The training pool must span many repos, and the eval must be out-of-domain (OOD) |
| As of Nov 18-19 **no team reports an E4B LoRA beating base beyond noise** (SFT on public / teacher trajectories, RFT, on-policy distillation, GRPO) | discussions 750961, 753793, 752797, 760014, 760309, the "0.29" thread | The bar is noise. Measure variance first and gate every step. Keep a non-LoRA final selection |
| LoRA decode is 10-25% slower; one zero-B adapter scored 50/129 vs base 57/129 from timeouts alone | 760309, 751596 | Small rank, measure time per task, possibly shorter budgets |
| alpha/r = 2 caused repetition loops; alpha = r was fine. Thinking off in training data but on at inference gave huge thoughts and timeouts | 750713 | alpha = r. The trained policy must run with the **same thinking setting and the same prompts** as in training |
| vLLM in the wheelhouse supports LoRA on Gemma4 (patched; PyPI 0.19.1 does not), including on the W4A16 base. Adapter keys may only name language-model `q/k/v/o/gate/up/down_proj`; tower keys raise ValueError. No DoRA, no `modules_to_save`, no bias. Harness sets max-loras / max-lora-rank from the files | `.venv/.../vllm/model_executor/models/gemma4*.py`, `lora/peft_helper.py`, `adk_submission/server.py:781` | PEFT `target_modules` regex limited to `.*language_model.*\.(q|k|v|o|gate|up|down)_proj`. Use the key layout of `competition_data/sample_submission/adapters/main_lora` |
| Training base: `google/gemma-4-E4B-it-qat-q4_0-unquantized` (bf16; the w4a16-ct is derived from it), or w4a16-ct dequantized | model card l.7; host in 748287 | Not plain `gemma-4-E4B-it` |
| E4B: 42 layers; layers 24-41 share KV (no k/v_proj); global layers have head_dim 512 (no FlashAttention-2); PLE table 2.8B params bf16; vocab 262k | checkpoint config | Need chunked/fused cross-entropy (Liger / cut-CE, softcap 30) and SDPA/flex attention. The PLE table can stay frozen (or go to CPU) |
| `swegemma eval` takes `--tasks/--snapshots-dir/--image`; `scripts/eval.sh` has `PORT_OVERRIDE` | `swegemma/cli.py`, `scripts/eval.sh:24` | Rollouts can use the **official harness unchanged**: tasks from other repos in swegemma format, plus a logging proxy in front of vLLM |
| Harness strips future git history; grader restores test files and applies the hidden test_patch | HARNESS_README §4 | The usual SWE-RL reward hacks (git log of future commits, editing tests) are mostly closed already |
| Literature: SFT before RL is needed at 4-8B unless the base is already competent in the harness. RL from 293 tasks works (SkyRL-v0, ProRL: Qwen3-4B 14.8 to 21.2; Polar: Qwen3.5-4B, black-box harness, 3.8 to 26.4). LoRA rank 1-16 matches full fine-tuning for RL (Thinking Machines), with LR about 10x the full-FT LR, applied to all layers incl. MLP | research notes | RL is viable at our scale **only** with a several-hundred-task, many-repo pool whose tasks sit at the frontier (pass@8 between 1/8 and 7/8) |
| Local GPUs: 5070 Ti 16 GB + 4070 SUPER 12 GB, 32 cores, 62 GB RAM | nvidia-smi | Rollouts can run locally (that is what eval does). GRPO training at 16-32k tokens needs a rented 80 GB GPU |

## 1. Design in one picture

```
            task pool (many repos, swegemma format)            frozen agent config (prompts, budgets, thinking)
                         |                                                   |
                         v                                                   v
   swegemma eval (official, unchanged) --(PORT_OVERRIDE)--> logging proxy --> vLLM + adapters/policy_k
          |  traces, task_results (resolved = reward)          |  per request: prompt_token_ids,
          |                                                    |  completion_token_ids, logprobs, task id
          +----------------------------> join by task -------->+
                                               |
                                               v
                  group by task (8 rollouts), advantage = r - mean(r_others), drop all-0 / all-1 groups,
                  mask truncated / overflowed / infra-error rollouts
                                               |
                                               v
                      PG trainer (PEFT LoRA on bf16 QAT-unquantized base): clipped ratio vs logged
                      logprobs (truncated IS), loss on completion tokens only, no KL or tiny KL
                                               |
                                               v
                       adapters/policy_{k+1} -> gate eval on OOD set -> next iteration
```

The trainer takes `(prompt_ids, completion_ids, old_logprobs, advantage)`. With advantage = 1 on successes and 0 elsewhere it is rejection-sampling fine-tuning (RFT), so **the same code does the SFT warm start and GRPO**.

Why "iterated batch on-policy" instead of a full online framework (verl/SkyRL/rLLM): the policy must behave well inside **this** harness, with its prompt layout, nudges, budget warnings, tool JSON and thought stripping. Re-implementing the agent loop in a framework creates train/serve mismatch, which kills small-model gains (Polar's point). The proxy approach is Polar's black-box idea built on code we already trust (`eval_fixed.sh`, `run_folders.py`, `atif_events.py`). The loss of fully online updates is acceptable at 3-5 iterations.

## 2. Key decision: thinking off for the trained policy (gate G1)

With thinking on, Gemma's template strips earlier thoughts, so each turn's prompt is not a prefix of the next one. Every turn then becomes its own training sample: sum over turns of prompt length, about 20-30x the compute, plus a long thought-length mismatch risk. With `thinking_budget: 0` a whole trajectory is (ideally) one token sequence, so it trains in one forward pass at about 20k tokens. Inference is also faster, which offsets the LoRA slowdown. Discussion 760014 reports base zero-think as their best E4B config (16 on 114 tasks).
- **G1:** run our best config with thinking off on all 129 locally (2 runs). If it is within noise of thinking-on, train no-think. Otherwise keep per-turn samples and accept the cost (fewer tasks per iteration).
- Check the prefix property on logged requests: turn t's `prompt_token_ids` must start with turn t-1's prompt + completion. Where it breaks (template re-render of tool calls), split into segments.

## 3. Phases and schedule

### Phase 0: plumbing and baselines (Nov 20-21, local, no cloud)
1. **Freeze the agent config** to train against: single-agent coder, our best prompt (v10 or v12 coder; pick by local score). Sub-agents multiply sequences and attribution problems. Any later prompt change invalidates the adapter.
2. **Zero-init adapter smoke:** r=8, alpha=8, B=0, language-model q/k/v/o/gate/up/down. Serve via `scripts/serve.py` (adapters/ is already wired). Confirm in the traces that requests hit the adapter name. Expect the same score as base. Measure **time per task and tokens/s with vs without LoRA**.
3. **Variance:** 3 runs of the frozen config on 129 (or 112 gradeable). Record mean and SD of solved count and per-task pass rate. This is the noise floor every later gate uses (expect SD of about 2 tasks).
4. **Logging proxy** (~150 lines, aiohttp/FastAPI): forwards OpenAI chat requests to vLLM and adds `return_token_ids` / `logprobs` (verify field names in vLLM 0.19.1: `return_token_ids`, `prompt_logprobs`, `logprobs`). It writes one JSONL row per request: request messages, prompt ids, completion ids, sampled logprobs, timestamp, and task id (matched by the problem statement inside the first user message). Run `eval.sh` with `PORT_OVERRIDE=<proxy port>`.
5. **G1** (thinking) as above.

### Phase 1: task pool and OOD eval set (Nov 20-23, in parallel with Phase 0)
This is the most important piece and the one most teams skipped.
- **OOD eval set (never trained on):** about 60 tasks from repos absent from our training pool, mirroring the hidden test (other repos, gold-validated). First candidate: Kaggle dataset `ozgung/g4-oodc` (186 tasks / 148 repos; check its format). Split it **by repo**: about 60 tasks for eval, the rest for training.
- **Training pool (target 400-800 tasks, many repos):** in order of conversion effort,
  1. g4-oodc remainder (already competition-shaped, if so),
  2. SWE-Gym (2.4k tasks, 11 repos) / SWE-rebench / R2E-Gym tasks for pure-Python repos with light dependencies,
  3. self-mined commits from more pure-Python libraries (src+tests commits, revert non-test part, keep fail-to-pass, back-translate issue text with an LLM), as in R2E-Gym SWE-Gen,
  4. our 129 (in-domain extra; at most about 20% of the pool).
- Conversion = swegemma `tasks.jsonl` + snapshot tgz + offline wheels per repo, built with `scripts/local_env/build_envs.py` logic. **Validate each task with MODE=gold (must pass) and MODE=empty (must fail)** via `run_folders.py`. Drop tasks that fail either check, take >2 min to grade, or need network.
- External data must be public (competition rules). Teacher models are allowed only if their terms permit.

### Phase 2: frontier sweep + RFT warm start (Nov 22-25)
1. Run the frozen base config **8x on the whole pool**, through the proxy (this is iteration 0's rollouts). Locally that is about 600 tasks x 8 at about 2 min each on 1 GPU (concurrency 4), which is far too slow. **Rent a VM** (not a container host; Docker must run inside it): 1x H100/A100 80GB + 64-96 vCPU + 256 GB RAM (e.g. Lambda, GCP a3/a2 VM). Run vLLM bf16 with concurrency 32-48 and the same harness. Estimate 5k rollouts x 2.5 min / 40 is about 5-6 h.
2. Keep tasks with mixed outcomes (pass@8 in [1/8, 7/8]); expect 20-35% of the pool. That gives the RL set. The all-fail tasks are where a teacher would help; the all-pass tasks are useless.
3. **RFT warm start** (optional, gate G2): train on the shortest successful trajectory per task (max 2 per task, dedupe). LoRA r=16, alpha=16, LR 1e-4, 1-2 epochs, loss on assistant tokens only, from logged token ids (no re-tokenization). Only if Phase 0 showed format failures (rejected edit_file args, text replies instead of calls) do we expect a gain here. RFT mostly fixes style. SWE-Gym saw self-training collapse in OpenHands, hence a gate, not a default.
   - **G2:** OOD eval (2 runs) and 129 (1 run). Accept only if OOD mean >= base mean and time per task <= base +10%. Otherwise go to RL from base.

### Phase 3: GRPO iterations (Nov 25-Nov 30)
Per iteration (target 4-6 h on the rented VM):
- Rollouts: about 100-150 frontier tasks x 8 with the current adapter (vLLM `--enable-lora`, adapter swapped per iteration). Refresh the frontier set every iteration (tasks drift to all-pass).
- Reward: 1 if the grader resolves, else 0. Small penalty (-0.1) only for *no patch at all*, optional. No shaping on intermediate steps (reward hacking risk, and no evidence it helps).
- Advantage: leave-one-out mean per task group, no std normalization (Dr.GRPO / DeepSWE GRPO++). Mask rollouts that ended on context overflow, the time limit or infra error (DeepSWE "compact filtering"). Drop all-0 / all-1 groups.
- Loss: token-level PPO-clip with clip-high (eps 0.2 / 0.28) against logged vLLM logprobs, truncated IS ratio (cap 2), 1 epoch over the batch (fully on-policy), normalize by a constant (max tokens), KL 0 (or 1e-3 to the iteration-0 policy if it drifts).
- LoRA: r=8-16, alpha=r, all 7 projections on the language model only, LR 1e-5 to 3e-5 (full-FT RL uses about 1e-6, x10 for LoRA), bf16 base, gradient checkpointing, Liger fused CE, SDPA/flex attention. Batch = one iteration's data, mini-batch 8 sequences.
- Gate each iteration (**G3**): OOD eval x2 + time per task. Keep the best checkpoint; stop when two iterations in a row fail to improve.
- Watch: tool-call format errors, average calls per task, time per task, empty-patch rate, thought length (if thinking stays on). These move before the score does.

### Phase 4: Kaggle validation and selection (Nov 29-Dec 2)
- Submit the best adapter when it beats base on OOD by more than about 1 SD on two runs. Use 1-2 daily slots. Submit no earlier test LoRA runs except one zero-B adapter early (Phase 0) **only** if we need the Kaggle time-per-task penalty measured; 760309 already reports it.
- Final selection: (A) best non-LoRA submission, (B) best LoRA submission, if it passed G3 and its Kaggle public score is not below A's minus noise. Otherwise both non-LoRA.

## 4. Training stack choice
- **Trainer:** a small custom PyTorch loop on PEFT + transformers 5.13 (the local version, with the KV-sharing fix) + Liger kernels. TRL `GRPOTrainer` and verl own the rollout loop, which we deliberately keep in the harness. We only need a loss over pre-collected token sequences. The same script does RFT (advantage = 1) and GRPO.
- Check before Phase 2: Gemma 4 E4B forward on 16-24k tokens with flex/SDPA fits in 80 GB with LoRA and gradient checkpointing (expected about 25-40 GB). Locally, QLoRA at 16k on the 5070 Ti is feasible for RFT debugging only.
- **Export:** save PEFT adapter, rename keys to the sample submission layout, check `adapter_config.json` (r, lora_alpha, target_modules, no bias/DoRA), load it in the local official vLLM (`serve.py`) and run 5 tasks before any long eval. Verify the adapter applies (non-zero diff in logprobs vs base on a fixed prompt).

## 5. Budget
- Cloud: 1x H100 80GB VM with 64+ vCPU for about 5 days of active use (Phase 2-3) is roughly 60-80 h at $3-5/h, about $250-400. Rollouts are CPU-bound by sandboxes (2 vCPU / 4 GB each); size vCPU for 32-48 concurrent containers.
- Local: Phase 0/1 and all OOD gate evals can run on the 5070 Ti (about 60 tasks at concurrency 4 is about 35-45 min per run).
- People-time: proxy 0.5 d; task conversion and validation 2-3 d (the long pole); trainer + export 1.5 d; ops for each iteration 0.5 d.

## 6. Risks and kill criteria
| risk | sign | response |
|---|---|---|
| Not enough frontier tasks (base solves ~12%) | <80 mixed groups after the sweep | Add easier tasks (single-file fixes, SWE-smith style injected bugs in pool repos), or raise rollouts to 16 per task |
| LoRA slowdown eats the time budget | time/task +>15% with the zero-B adapter | Lower rank, MLP-only, cut `max_output_tokens`, no-think |
| Adapter learns style, not skill (what other teams saw) | calls/task drops, OOD score flat | Stop after G3 fails twice; ship non-LoRA |
| Train/serve mismatch | logged-vs-trainer logprob gap large (mean abs >0.05 nats on the base policy) | Check chat template / token ids; train on w4a16-dequantized weights instead of unquantized QAT |
| Overfitting to pool repos | 129 score up, OOD flat | More repos, fewer rollouts per repo, early stop |
| Phase 1 conversion runs late | <300 validated tasks by Nov 24 | Run RL on what exists plus the 129 with a repo-held-out eval; cut Phase 2 RFT |
| Kaggle submission errors with adapters | "Notebook Threw Exception" | Validate the zip with `adk_submission.validate_directory` + offline compile; model name `gemma-4-e4b-it` in zips |

## 7. Day-by-day
| date | work |
|---|---|
| Nov 20 | freeze config; zero-B adapter smoke and timing; proxy; start 3x variance runs; inspect g4-oodc |
| Nov 21 | G1 (thinking) runs; token-prefix check; start task conversion; trainer skeleton (RFT mode) on local QLoRA 4k test |
| Nov 22 | conversion + gold/empty validation; OOD set fixed; export path tested end-to-end (train 20 steps, serve, 5 tasks) |
| Nov 23 | rent VM; harness + vLLM + proxy on VM; pilot sweep 50 tasks x 8 |
| Nov 24 | full pool sweep (iteration 0); frontier set; RFT train |
| Nov 25 | G2 eval; GRPO iteration 1 |
| Nov 26-29 | GRPO iterations 2-5, gate each |
| Nov 30 | first Kaggle LoRA submission if G3 passed |
| Dec 1 | second confirm / fallback submission |
| Dec 2 | select finals (A non-LoRA, B LoRA if earned) |
