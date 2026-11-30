## Example of a whole task

This example is from another repository, so none of its names exist here. It only shows the order of calls.
Issue: "parse_duration('90m') returns 90 seconds".
1. search parse_duration minutes: the best file is durations.py, with the function parse_duration at lines 40-71.
2. view durations.py 40 71: the unit table maps "m" to 1.
3. edit_file: old_string is two lines copied from that view, new_string is the same two lines with "m" mapped to 60.
4. tests: PASSED.
5. review: no flags.
6. DONE.
One search, one view, one edit, tests, review, DONE: six calls in two minutes.

