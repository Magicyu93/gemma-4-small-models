# Offline compile check of a submission (no vLLM): compile_submission with stub tools; prints agents, tools, prompt size.
import sys, asyncio
from swegemma.cli import _build_cli_model_registry
from adk_submission.compiler import compile_submission
from adk_submission.discovery import discover_declared_models
sub = sys.argv[1]
print("declared models:", list(discover_declared_models(sub)))
models = _build_cli_model_registry(sub)
def run_command(command: str) -> dict: return {}
def read_file(filepath: str, start_line: int = 0, end_line: int = 0) -> dict: return {}
def edit_file(filepath: str, old_string: str, new_string: str) -> dict: return {}
def write_file(filepath: str, content: str) -> dict: return {}
def submit_patch() -> dict: return {}
tools = dict(run_command=run_command, read_file=read_file, edit_file=edit_file, write_file=write_file, submit_patch=submit_patch, get_status=lambda: {})
agent = compile_submission(submission_dir=sub, tool_registry=tools, model_registry=models)
llms = []
def show(a, d=0):
    print("  " * d + f"{type(a).__name__} {a.name}", "max_iter=%s" % getattr(a, "max_iterations", "-"),
          "output_key=%s" % getattr(a, "output_key", None), "include_contents=%s" % getattr(a, "include_contents", None),
          "tools=%s" % [getattr(t, "name", getattr(t, "__name__", type(t).__name__)) for t in (getattr(a, "tools", None) or [])])
    if hasattr(a, "instruction"): llms.append(a)
    for s in getattr(a, "sub_agents", []) or []: show(s, d + 1)
show(agent)
from swegemma.harness.agent_runner import _extract_declared_tools
print("declared tools:", sorted(_extract_declared_tools(agent)))
from google.adk.utils.instructions_utils import inject_session_state
class Ctx:
    def __init__(self, state): self._state = state; self.state = state; self._invocation_context = self
    session = property(lambda self: type("S", (), {"state": self._state})())
full = {"findings": "EXPLORED\nWHERE {x}", "scout_findings": "SCOUTED x", "locate_findings": "LOCATED {y}", "plan": "PLAN\n1. `a.py` `f`: x {not_a_var}", "exec_status": "PASS changed f"}
for a in llms:
    for st in ({}, full):
        try:
            txt = asyncio.run(inject_session_state(a.instruction, Ctx(dict(st))))
            print(f"  {a.name:10s} state={'full' if st else 'empty'} ok {len(txt)} chars ~{len(txt)//4} tok;",
                  "renders:", [k for k, v in st.items() if v.splitlines()[0] in txt])
        except Exception as e:
            print(f"  {a.name} RENDER ERROR {type(e).__name__}: {e}")
