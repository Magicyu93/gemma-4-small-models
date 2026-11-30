ROOT = "/workspace"
TREES = ("w1", "w2")        # v24: each of the two attempts has its own copy of the repository, /workspace/w1 and /w2
SHARED = "/tmp/swe"         # the session clock, the suite result and the picker's files


def _tree():
    t = os.environ.get("SWE_TREE", "")
    if t in TREES:
        return t
    try:
        cwd = os.getcwd()
    except OSError:
        return ""
    for t in TREES:
        if cwd == ROOT + "/" + t or cwd.startswith(ROOT + "/" + t + "/"):
            return t
    return ""


TREE = _tree()              # "" outside the copies (the picker, or a submission without copies)
WS = ROOT + "/" + TREE if TREE else ROOT
STATE = "/tmp/swe_" + TREE if TREE else SHARED
PFX = TREE + "/" if TREE else ""
TWIN_SECS = 360             # an attempt's time; the rest of the 8 minutes is the picker's
TWIN_STOP = 15              # commands stop this many seconds before that
TWIN_CALLS = 40             # helper commands per attempt (the session has 100 tool calls for both and the picker)
BUDGET = TWIN_SECS if TREE else 8 * 60
BUDGET_LABEL = "6m" if TREE else "8m"
RAW0, RAW1 = ("\x01", "\x02") if TREE else ("", "")     # around file text that must reach the agent unchanged
DONE_TEXT = "reply with the single word DONE"
TIME_UP = ("The time for this attempt is over and the commands are switched off. Do not call any tool. Reply with "
           "the single word DONE: your changes are collected as they are.")
CALLS_UP = ("This attempt has used its calls and the commands are switched off. Do not call any tool. Reply with "
            "the single word DONE: your changes are collected as they are.")
NO_TREE = ("This command only works inside your own copy of the repository. Send the same command again with "
           "`cd ` and your folder (it is named in your instructions and in your setup output) and ` && ` in front.")
