#!/usr/bin/env zsh
# Grades the picker's unchosen patches of the given two-attempt runs with the real grader (no model). usage: grade_pairs.sh <run dir> ...
cd ${0:A:h:h:h}
O=results/replay/pairs
mkdir -p $O; echo 'print("ok")' > $O/check.py
python3 -B scripts/v24/grade_pairs.py collect $@
for d in $@; do
  n=${d:t}
  [[ -d $O/$n/patches ]] || continue
  ids=($(ls $O/$n/patches | sed 's/\.patch$//'))
  PROBE_PATCHES=$O/$n/patches PROBE_CHECK=$O/check.py PROBE_OUT=$O/$n/out PROBE_HIDDEN=0 PYTHONDONTWRITEBYTECODE=1 \
    .venv/bin/python -B scripts/local_env/run_folders.py --mode probe --submission submissions/v24e_e4b --results $O/$n/res \
    --concurrency 6 --task-ids $ids --timeout-seconds 240 > $O/$n/run.log 2>&1
  echo "$n: graded $(cat $O/$n/res/groups/*/task_results.jsonl | wc -l) of ${#ids}, applied $(grep -l APPLIED $O/$n/out/*.txt | wc -l)"
done
python3 -B scripts/v24/grade_pairs.py merge
