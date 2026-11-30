# Context length vs agent behaviour (E4B / E2B)

Found 2026-11-24 while discussing the KV cache with the user (user: "a very interesting direction to research").
Script: `scripts/eval/context_repeats.py <run> [<run> ...]` (reads ATIF traces; each call's `prompt_tokens`).

## Finding

Small Gemma 4 models accept the full window (32,768 tokens on the scorer; 27,648 prompt for the coder after the
5,120 output reserve), but their **effective** context is much shorter. Past ~10k prompt tokens about half of all
calls are exact repeats of an earlier call in the same task, and most `edit_file` calls re-send an edit that already
failed. The smaller model (E2B) degrades earlier and further than E4B with the same agent.

"repeat" = same function and same arguments as an earlier call in the task. "failed-edit" = share of `edit_file` calls
identical to an earlier `edit_file` that returned an error. "resolved" = share of the bucket's calls that belong to
tasks that were finally resolved.

### v16 A4 (r1 + r2, 258 tasks, thinking 2048)

| Prompt tokens | Calls | Repeat | Failed-edit re-send | From resolved tasks |
|---|---|---|---|---|
| 0-5k | 1,026 | 2% | 4% | 14% |
| 5-10k | 2,195 | 21% | 27% | 9% |
| 10-15k | 1,239 | 45% | 56% | 4% |
| 15-20k | 498 | 52% | 58% | 4% |
| 20-27k | 242 | 52% | 58% | 2% |

### Same measure on other runs

| Prompt tokens | A4 thinking 4096 | A0 r1+r2 (stock tools) | v4 E4B (thinking 3072) | **v4 E2B** (same agent) |
|---|---|---|---|---|
| 0-5k | 2% | 5% | 1% | 1% |
| 5-10k | 17% | 21% | 9% | **25%** |
| 10-15k | 46% | 38% | 32% | **52%** |
| 15-20k | 60% | 57% | 38% | **60%** |
| 20-27k | 55% | 67% | 43% | **68%** |

(Repeat column only. v4 E2B failed-edit re-sends: 41% at 5-10k, 82% at 20-27k, vs v4 E4B 15% and 38%.)

Observations:
- The curve is the same shape in every run: near zero under 5k, then rising steeply between 5k and 15k.
- Model size: with the identical v4 agent, E2B repeats ~3x as often as E4B at 5-10k (25% vs 9%) and 68% vs 43% at
  20k+. Smaller model, shorter effective context.
- Thinking budget seems to shift the curve: v4 E4B (3072) is lowest; A0/A4 (1024-2048) higher; A4 at 4096 is not
  lower than A4 at 2048, so it isn't monotonic (and the agents differ). Earlier finding: a thought cut by the budget
  makes E4B re-send its last call (docs/v16_plan.md).
- Resolved tasks rarely get long: 14% of 0-5k calls come from resolved tasks, 2% of 20k+ calls.
- Where the tokens come from (A4): fixed part ~3.5k (system 962, issue median 1,330, tool schemas + template ~1,260);
  then ~415 tokens per call (median). Biggest consumers: `view` (600k tokens over both runs), `search` (442k),
  `pytest` (306k, one result 22k). Median task peaks at 10.6k, p90 21.7k.

## Caveats (not yet causal)

1. Selection: tasks where the model is stuck are the ones that get long, so length and repeats share a cause.
2. Reverse causation: a repeat loop makes the prompt longer (every repeated call adds a result).
3. Agents differ between columns (prompts, tools, thinking budget), so cross-run comparisons are rough; the E2B vs E4B
   v4 pair is the cleanest (same submission design, different model).

## Research directions

1. **Causal test offline (no agent run needed).** Take trace prefixes at a fixed point (e.g. the 8th call of a task
   that was going well), insert N tokens of realistic but irrelevant history (other tasks' view/search results) before
   the latest turn, and ask the model for the next action through vLLM. Measure repeats / plausible next actions vs N
   (0, 4k, 8k, 12k). Same for E2B. This separates "length hurts" from "stuck tasks get long".
2. **Where in the context it loses track.** Plant a fact early (e.g. a failed edit result) and check whether the
   model repeats that edit as the distance grows; compare with the same fact placed near the end.
3. **Mitigations inside the harness rules** (no callbacks, no compaction hook; see harness facts):
   - Keep tool output smaller still (view/search caps, quieter edit results), and measure prompt growth per call.
   - A helper-side "context meter": tools log their output sizes to /tmp/swe, estimate the history size, and at
     ~10k add "you are repeating; change approach / make the edit now" to the bracket line.
   - Extend the repeat guard from view/search to every command (the stock `edit_file` can't be wrapped; A6 showed
     E4B won't edit through shell text).
   - Fresh-context hand-off: a SequentialAgent/LoopAgent stage with `include_contents: none` that starts from a short
     written state (findings, failed attempts) instead of the full history. v13-v15 pipelines used fresh sub-agents
     but never measured this curve; worth re-reading their traces with this script (v15 traces lack per-call usage).
4. **Track it per run.** Add the bucketed repeat rate and "calls after 10k" to `scripts/eval/metrics.py` /
   `run_summary.html`, so every ladder step shows whether it keeps the coder under ~10k longer.
