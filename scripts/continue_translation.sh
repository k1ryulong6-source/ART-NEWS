#!/usr/bin/env bash
# Start the next translation batch unless another data writer already waits.
# GitHub keeps one pending run per concurrency group, so a new dispatch would
# cancel a waiting collection, cleanup or import. Those runs come first; a
# collection dispatches translation itself when it finishes.
set -u
writers='["refresh.yml","cleanup.yml","translations.yml","acceptance.yml","verify-gemini.yml","autotranslate.yml"]'
# If GitHub cannot list runs, skip the extra batch rather than fail a run whose
# translations were already saved. The schedule starts the chain again.
waiting=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs?branch=main&per_page=60" \
  | jq --argjson writers "$writers" --arg self "${GITHUB_RUN_ID:-}" \
    '[.workflow_runs[] | select(.status != "completed" and (.id | tostring) != $self)
      | (.path | split("/") | last | split("@") | first) | select(. as $name | $writers | index($name))] | length' \
  || echo unknown)
if [ "$waiting" = '0' ]; then
  exec bash "$(dirname "$0")/dispatch_workflow.sh" autotranslate.yml
fi
echo "No extra translation batch: ${waiting:-unknown} data runs are active or waiting."
