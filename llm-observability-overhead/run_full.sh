#!/bin/zsh
# Full run: 3 repeats. Per repeat, the three backends take turns (order rotated); only the backend under test is running.
# Within a backend: its venv's baseline (steady), then every setup x scenario. Resumable: a finished (tool, scenario, rep)
# in results/runs.jsonl is skipped. Start from Terminal with the Mac on AC power and the lid open:
#   nohup caffeinate -dims ./run_full.sh > results/full.log 2>&1 &
cd "${0:A:h}"
done_run() {  # done_run <venv> <tool> <scenario> <rep>
  grep -qE "\"tool\": \"$2\", \"scenario\": \"$3\", \"rep\": $4, \"run_id\": \"[^\"]+\", \"venv\": \".venv-$1\"" results/runs.jsonl 2>/dev/null; }
up() {  # start one backend, stop the others, wait for health
  case $1 in
    phoenix)  (cd langfuse && docker compose -p hnlf stop >/dev/null 2>&1); (cd openlit && docker compose -p hnol stop >/dev/null 2>&1)
              docker unpause hn-phoenix >/dev/null 2>&1; docker start hn-phoenix >/dev/null; url=http://127.0.0.1:6006/healthz ;;
    langfuse) docker stop hn-phoenix >/dev/null 2>&1; (cd openlit && docker compose -p hnol stop >/dev/null 2>&1)
              docker unpause hnlf-langfuse-web-1 >/dev/null 2>&1; (cd langfuse && docker compose -p hnlf --env-file .env up -d --wait >/dev/null 2>&1)
              url=http://127.0.0.1:13000/api/public/health ;;
    openlit)  docker stop hn-phoenix >/dev/null 2>&1; (cd langfuse && docker compose -p hnlf stop >/dev/null 2>&1)
              docker unpause openlit >/dev/null 2>&1; (cd openlit && docker compose -p hnol --env-file .env up -d --wait >/dev/null 2>&1)
              url=http://127.0.0.1:14318/health ;;
  esac
  until curl -sf $url >/dev/null; do sleep 2; done; sleep 10  # settle after start
}
one() {  # one <venv> <tool> <scenario> <rep>
  done_run $1 $2 $3 $4 && return
  while pmset -g batt | grep -q "Battery Power"; do  # on battery the Mac can sleep mid-run (it did, 2026-12-13 21:08)
    echo "### WAITING for AC power $(date +%T)"; sleep 60; done
  echo "### $2 $3 r$4 $(date +%T)"
  .venv-$1/bin/python3 run.py --tool $2 --scenario $3 --rep $4 || echo "### FAILED $2 $3 r$4"
}
curl -sf http://127.0.0.1:18080/stats >/dev/null || { nohup .venv-phoenix/bin/python3 fake_llm/server.py >> results/fake_llm.log 2>&1 &
  until curl -sf http://127.0.0.1:18080/stats >/dev/null; do sleep 1; done; }
G=(phoenix langfuse openlit)
for r in 0 1 2; do
  for i in 0 1 2; do
    g=${G[$(( (i + r) % 3 + 1 ))]}
    up $g
    one $g baseline steady $r
    case $g in
      phoenix)  setups=(phoenix-batch phoenix-default) ;;
      langfuse) setups=(langfuse) ;;
      openlit)  setups=(openlit) ;;
    esac
    for t in $setups; do
      for s in steady pause kill outage; do
        up $g   # every scenario starts from a healthy, unpaused backend
        one $g $t $s $r
      done
    done
  done
done
echo "### ALL DONE $(date +%T)"
