# Third-party material

The MIT license in `LICENSE` covers this repository's own code, prompts and documents. It does not cover:

- **The competition harness and data.** `swegemma`, `adk-submission`, `adk-eval-core`, the patched vLLM build, the
  task data and the sandbox Dockerfile come from the Kaggle competition
  [Gemma 4 Developer Agent](https://www.kaggle.com/competitions/gemma-4-developer-agent) and the dataset
  `metric/gemma-4-developer-agent-wheelhouse`. They are not included; `setup.sh` downloads them under their own terms.
- **Gemma 4 models**, used under the [Gemma terms of use](https://ai.google.dev/gemma/terms).
- **`submissions/igor_v2_e4b`, `submissions/igor_v2_e2b`**: the agent from the public Kaggle notebook
  [Gemma 4 Budget-Aware Coding Agent v2](https://www.kaggle.com/code/flexonafft/gemma-4-budget-aware-coding-agent-v2)
  by its author on Kaggle, with only the `model:` line changed. Public Kaggle notebooks are released under the
  Apache 2.0 license. It was the starting baseline here.
- **`submissions/v0_*`** start from the competition's sample submission.
- **`local_env/extra_wheels/`**: unmodified wheels of open-source packages from PyPI (asttokens, blinker,
  brotlicffi, cffi, decorator, dirty-equals, executing, httpbin, inline-snapshot, orjson, Pygments,
  python-multipart, six, ujson), each under its own license. They supply test dependencies the shipped task
  wheels lack; `local_env/extras.json` gives the reason for each.
- **`trace_viewer/`**: a copy of the frontend of [LLM Visualizer](https://github.com/Magicyu93/LLM-visualizer)
  (same author as this repository), plus `static-shim.js`, which replays traces without its server. The files in
  `trace_viewer/vendor/` keep their own licenses: Preact (MIT), htm (Apache 2.0), marked (MIT) and DOMPurify
  (Apache 2.0 or MPL 2.0).
- **`trace_viewer/traces/`**: agent traces of 10 runs. They quote issue statements and code from the open-source
  repositories the tasks come from (FastAPI, Rich, Requests, HTTPX), under those projects' licenses (MIT, Apache
  2.0, BSD).
