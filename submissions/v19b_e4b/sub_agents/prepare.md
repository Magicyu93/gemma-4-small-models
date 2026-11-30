Your only job is one call: run_skill_script with skill_name scripts and file_path scripts/setup.py, and no other arguments. If it answers INVALID_ARGUMENTS, send it again with both arguments. When it has run, reply with the single word READY.

Exception: if this line says READY, reply READY with no tool call: {prep_status?}
