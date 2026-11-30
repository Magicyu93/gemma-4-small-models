# Agent-written tests vs. the hidden tests (v12 smoke, v13, v14, v15)

Built 2026-11-24. Run every script from this folder with `PYTHONPATH=. ../../../../.venv/bin/python <script>`;
they write their intermediate JSON files next to themselves.

| Script | What it does |
| --- | --- |
| `extract.py` | Every version of the agent's test, the check verdicts and the timing, from the traces -> `data.json` |
| `procA.py` | In-trace view: test status at hand-off, cost, the gate's verdict against the real result |
| `mimic.py` | Static comparison of each agent test with the task's hidden test -> `mimic.json` |
| `gold.py`, `why.py` | v14 / v15 gold replays (`results/repro_probe/m0`, `m3probe`) by class and by reason |
| `build_v13.py`, `probe_v13.py` | Gold replay of v13's `/tmp/test_issue.py` (run with `../run_probe.sh`, `CHECK=probe_v13.py`) |
| `v13gold.py` | Classes for the v13 replay (`results/repro_probe/v13_test`) |
| `show.py` | One task: statement, agent test, replay result, hidden test, gold patch |
