#!/usr/bin/env zsh
# variant.sh <task> <label> <wheel-glob>...   gold (and empty if gold passes) with the given wheels replacing same-named ones
setopt EXTENDED_GLOB
S=${0:A:h}; P=${S:h:h}; cd $P
t=$1; label=$2; shift 2
env=$(python3 -c "import json;print([json.loads(l)['image'].split(':')[1] for l in open('$P/../gemma-4-developer-agent/harness/gold_validation.jsonl') if json.loads(l)['instance_id']=='$t'][0])")
d=$S/variants/${t}_$label; rm -rf $d; mkdir -p $d/wheels $d/tmp; ln -s $P/competition_data/sandbox $d/sandbox
grep "\"instance_id\": \"$t\"" $S/envs/$env/tasks.jsonl > $d/tasks.jsonl
repl=(); for g in $@; do for w in $S/wheelcache/(#i)${~g}; do repl+=$w; done; done
names=(${(L)${repl:t}%%-*})
for w in $S/envs/$env/wheels/*; do n=${${w:t:l}%%-*}; (( ${names[(Ie)$n]} )) || ln -s ${w:A} $d/wheels/; done
for w in $repl; do ln -s $w $d/wheels/; done
c=(eval --tasks $d/tasks.jsonl --snapshots-dir competition_data/snapshots --image ${IMAGE:-swebench-sandbox:official} --submission-dir submissions/igor_v2_e4b --sandbox docker --display quiet)
TMPDIR=$d/tmp .venv/bin/python $S/gold_check.py $c --results-dir $d/res > $d/log 2>&1
g=$(python3 -c "import json;print(json.loads(open('$d/res/task_results.jsonl').readline())['resolved'])")
e=-; if [[ $g == True ]]; then TMPDIR=$d/tmp .venv/bin/swegemma $c --results-dir $d/res_empty --skip-agent-patch > $d/log_e 2>&1; e=$(python3 -c "import json;print(json.loads(open('$d/res_empty/task_results.jsonl').readline())['resolved'])"); fi
echo "$t $label gold=$g empty=$e"
