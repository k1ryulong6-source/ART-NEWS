#!/usr/bin/env bash
# Start the next translation batch unless another data writer is active or waits.
# GitHub keeps one pending run per concurrency group, so a new dispatch would
# cancel a waiting collection, cleanup or import. Those runs come first.
# A finished collection dispatches translation itself, but a failed one does
# not, so the chain is never simply dropped:
#   (no argument)  hand over to translation-continue.yml, outside the data lock
#   --patient      used there: look again every five minutes, for half an hour
set -uo pipefail
here="$(dirname "$0")"
patient="${1:-}"
writers='["refresh.yml","cleanup.yml","translations.yml","acceptance.yml","verify-gemini.yml","autotranslate.yml"]'
rounds=1
[ "$patient" = '--patient' ] && rounds=6

for round in $(seq 1 "$rounds"); do
  # An unreadable queue counts as busy: never risk cancelling a waiting run.
  busy=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs?branch=main&per_page=60" \
    | jq -er --argjson writers "$writers" --arg self "${GITHUB_RUN_ID:-}" \
      '[.workflow_runs[] | select(.status != "completed" and (.id | tostring) != $self)
        | (.path | split("/") | last | split("@") | first) | select(. as $name | $writers | index($name))] | join(" ")' \
    2>/dev/null) || busy=unknown
  if [ -z "$busy" ]; then
    exec bash "$here/dispatch_workflow.sh" autotranslate.yml
  fi
  case " $busy " in
    *' autotranslate.yml '*) echo 'Another translation batch is already active or waiting.'; exit 0 ;;
  esac
  echo "Data runs come first: $busy"
  [ "$round" -lt "$rounds" ] && sleep "${CONTINUE_RETRY_SECONDS:-300}"
done
if [ "$patient" = '--patient' ]; then
  echo 'Still busy after half an hour. The schedule starts the next batch.'
  exit 0
fi
exec bash "$here/dispatch_workflow.sh" translation-continue.yml -f wait_seconds=600
