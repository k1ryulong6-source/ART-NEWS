#!/usr/bin/env bash
# Dispatch a workflow on main. Retry short GitHub API failures (for example
# HTTP 500 on /dispatches) so a run whose data was already saved is not
# reported as failed. A dispatch that keeps failing still fails visibly.
# Usage: dispatch_workflow.sh WORKFLOW [extra gh workflow run arguments]
set -u
workflow="$1"
shift
attempts=4
delay="${DISPATCH_RETRY_SECONDS:-15}"
for attempt in $(seq 1 "$attempts"); do
  if gh workflow run "$workflow" --ref main --repo "$GITHUB_REPOSITORY" "$@"; then
    exit 0
  fi
  if [ "$attempt" -lt "$attempts" ]; then
    echo "Dispatch of $workflow failed (attempt $attempt of $attempts); retrying."
    sleep $((attempt * delay))
  fi
done
echo "::error::Could not dispatch $workflow after $attempts attempts"
exit 1
