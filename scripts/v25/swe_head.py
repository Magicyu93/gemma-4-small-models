ROOT = "/workspace"
TREES = @TREES@        # each attempt has its own copy of the repository: /workspace/w1, /workspace/w2, ...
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
TWIN_SECS = @SECS@             # an attempt's time; the rest of the session is the picker's
SESSION = @SESSION@               # the session limit in seconds (eval_config.yaml)
TWIN_STOP = 15              # commands stop this many seconds before that
TWIN_CALLS = @CALLS@             # helper commands per attempt (the session has 100 tool calls for all of them and the picker)
BUDGET = TWIN_SECS if TREE else SESSION
BUDGET_LABEL = "@LABEL@" if TREE else "%dm" % (SESSION // 60)
RAW0, RAW1 = ("\x01", "\x02") if TREE else ("", "")     # around file text that must reach the agent unchanged
DONE_TEXT = "reply with the single word DONE"
SPLIT = @SPLIT@               # each attempt is a locate agent, then a fix agent (the second setup call starts the fix phase)
LOCATE_SECS = 110           # after this the locate agent is told to answer
LOCATE_CALLS = 10
SELF_SUBMIT = @SELFSUBMIT@         # the attempts have submit_patch themselves: helper lines keep saying "call submit_patch"
# An attempt whose time or calls are over is told that its work is complete, not that something is forbidden: replayed
# on 19 real decisions after a refusal, "the commands are switched off ... reply DONE" got DONE in 16%, this wording 42%
# (a refused agent that keeps calling burns the session's tool calls: v24d full run, rich_4075, 45 refused calls).
COMPLETE = ("Your work on this task is complete and has been handed in. Nothing more can be changed. Reply with the "
            "single word DONE.")
TIME_UP = CALLS_UP = OTHER_DONE = COMPLETE
GRACE = @GRACE@                  # seconds an attempt may go on after another one finished cleanly; 0 = off
NO_TREE = ("This command only works inside your own copy of the repository. Send the same command again with "
           "`cd ` and your folder (it is named in your instructions and in your setup output) and ` && ` in front.")
