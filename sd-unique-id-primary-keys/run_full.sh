#!/bin/zsh
# Full run (amendment A1): 5 repeats x 4 variants, order rotated per repeat. Resumable: skips results that exist.
cd "${0:A:h}"
V=(uuidv4 uuidv7 bigint snowflake)
for r in 0 1 2 3 4; do
  for i in 0 1 2 3; do
    v=${V[$(( (i + r) % 4 + 1 ))]}
    [[ -f results/${v}_r${r}.json ]] && continue
    echo "### $v r$r $(date +%T)"
    .venv/bin/python3 run.py --variant $v --rep $r || echo "### FAILED $v r$r"
  done
done
echo "### ALL DONE $(date +%T)"
