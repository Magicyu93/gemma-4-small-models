"""Run the official swegemma eval with the Kaggle host notebook's context compaction turned on
(EventsCompactionConfig compaction_interval=15, overlap_size=2, token_threshold=14336, event_retention_size=5).
Local evals otherwise run without compaction, so sessions that pass 14,336 prompt tokens behave differently on Kaggle.
usage: python compact_eval.py eval <swegemma eval args...>   (run_folders.py uses it when SWE_KAGGLE_COMPACTION=1)"""
import sys
import warnings

from swegemma import cli
from swegemma.evaluate import Evaluator

warnings.filterwarnings("ignore", message=".*EXPERIMENTAL.*")
from google.adk.apps._configs import EventsCompactionConfig  # noqa: E402

_init = Evaluator.__init__


def _with_compaction(self, config):
    config.events_compaction_config = EventsCompactionConfig(
        compaction_interval=15, overlap_size=2, token_threshold=14336, event_retention_size=5)
    _init(self, config)


Evaluator.__init__ = _with_compaction
sys.exit(cli.main(sys.argv[1:]))
