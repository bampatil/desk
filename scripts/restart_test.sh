#!/usr/bin/env bash
# Ch 15 Done-when: a long job survives a worker restart. Start → submit → kill -9 mid-job → start again → job finishes.
cd "$(dirname "$0")/.." && PY=~/venvs/desk/bin/python
start() { $PY -m uvicorn desk.api:app --port 8100 > "logs/api_$1.log" 2>&1 & PID=$!; until curl -s localhost:8100/health >/dev/null; do sleep 1; done; }
start 1
J=$(curl -s -H 'Authorization: Bearer dev-ops' -d '{"kind":"refund","request":"Vindhya: overcharged on MS-10012, refund Rs 3,000"}' localhost:8100/jobs)
ID=$(echo "$J" | python3 -c 'import sys,json;print(json.load(sys.stdin)["job_id"])'); echo "submitted job $ID"
sleep 2; kill -9 $PID; sleep 1; echo "KILLED the service (kill -9) while job $ID was running"
python3 -c "import sqlite3;print('job status after kill:',sqlite3.connect('data/jobs.db').execute('select status from jobs where job_id=?',('$ID',)).fetchone()[0])"
start 2; grep resumed logs/api_2.log
for i in $(seq 60); do S=$(curl -s -H 'Authorization: Bearer dev-ops' localhost:8100/jobs/$ID | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])'); [ "$S" = queued ] || [ "$S" = running ] || break; sleep 2; done
echo "job status after restart: $S"
curl -s -H 'Authorization: Bearer dev-ops' localhost:8100/jobs/$ID | python3 -c 'import sys,json;print(json.dumps(json.load(sys.stdin)["result"])[:300])'
python3 -c "import sqlite3;print('refund payments for MS-10012:',sqlite3.connect('data/workflows.db').execute('select count(*) from refunds_paid where order_id=\"MS-10012\"').fetchone()[0])"
kill $PID
