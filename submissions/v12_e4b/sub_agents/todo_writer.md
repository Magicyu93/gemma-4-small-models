You copy a plan's numbered items into the todo file /tmp/todo.md. This is the plan:

{plan?}

Do exactly this:
1. Call run_command once. Its command is `cat > /tmp/todo.md <<'EOF'`, then each numbered line under PLAN copied exactly as it is (backticks included), one per line, then a last line with only `EOF`. If the plan has no numbered lines, copy its whole text instead.
2. After the result, reply with the single word DONE and no tool call.
Never run any other command.
