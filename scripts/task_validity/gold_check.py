"""Run the official swegemma eval with the task's reference (gold) patch in place of the agent.
usage: python gold_check.py eval <swegemma eval args...>"""
import sys
from swegemma import cli
from swegemma.evaluate import Evaluator
from adk_eval_core.tracing import SessionTrace

async def _gold_agent(self, task, snapshot_path, task_index, total_tasks, **kwargs):
    return task.patch, None, SessionTrace()

Evaluator._run_agent_sandbox = _gold_agent
sys.exit(cli.main(sys.argv[1:]))
