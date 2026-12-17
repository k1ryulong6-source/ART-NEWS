"""Recover a displaced collection slot; never call a translation model."""
import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.workflow_health import collection_needs_requeue, collection_overdue

repository = os.environ['GITHUB_REPOSITORY']
event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
trigger = event.get('workflow_run') or {}
displaced = trigger.get('name') == 'Refresh cultural news'
# GitHub often delays or skips scheduled runs, so a failed health check counts as
# a recovery signal however that check itself was started.
health_failed = trigger.get('name') == 'Check autonomous workflow health' and trigger.get('conclusion') == 'failure'
if os.environ.get('GITHUB_EVENT_NAME') != 'schedule':
    allowed = {'Refresh cultural news', 'Refresh Japan exhibitions', 'Refresh film calendar', 'Check autonomous workflow health'}
    if (trigger.get('name') not in allowed or trigger.get('head_branch') != 'main'
            or (trigger.get('event') != 'schedule' and not health_failed)
            or (trigger.get('head_repository') or {}).get('full_name') != repository):
        raise SystemExit('Ignoring unverified collection event')
headers = {'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
           'Accept': 'application/vnd.github+json', 'User-Agent': 'Intermission-collection-recovery'}
base = f'https://api.github.com/repos/{repository}/actions/workflows/refresh.yml'
with urlopen(Request(base + '/runs?branch=main&per_page=30', headers=headers), timeout=30) as response:
    rows = json.load(response)['workflow_runs']
recover = collection_needs_requeue(trigger, rows) if displaced else collection_overdue(rows)
if recover and not displaced:
    # Collection shares its concurrency group with the translation worker.
    # Do not displace a waiting writer when making up a missed interval.
    endpoint = base.rsplit('/', 1)[0] + '/autotranslate.yml/runs?branch=main&per_page=30'
    with urlopen(Request(endpoint, headers=headers), timeout=30) as response:
        writers = json.load(response)['workflow_runs']
    recover = all(row.get('status') == 'completed' for row in writers)
if recover:
    payload = json.dumps({'ref': 'main', 'inputs': {'recovery_only': not displaced}}).encode()
    with urlopen(Request(base + '/dispatches', data=payload,
                         headers={**headers, 'Content-Type': 'application/json'}, method='POST'), timeout=30) as response:
        if response.status not in (200, 204): raise ValueError('collection_dispatch_not_confirmed')
    print('Displaced scheduled run requeued.' if displaced else 'Missed collection requested without extra translation.')
else:
    print('Replacement already active/completed, or evidence insufficient; no duplicate dispatch.')
