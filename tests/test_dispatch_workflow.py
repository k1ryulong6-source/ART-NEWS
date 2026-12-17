import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/dispatch_workflow.sh'
FAKE_GH = '''#!/usr/bin/env bash
count=$(cat "$STATE" 2>/dev/null || echo 0)
count=$((count + 1))
echo "$count" > "$STATE"
echo "$*" >> "$STATE.calls"
[ "$count" -gt "$FAILURES" ]
'''


class DispatchWorkflowTest(unittest.TestCase):
    def run_script(self, failures):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            gh = tmp / 'gh'
            gh.write_text(FAKE_GH)
            gh.chmod(0o755)
            env = {**os.environ, 'PATH': f'{tmp}:{os.environ["PATH"]}', 'STATE': str(tmp / 'state'),
                   'FAILURES': str(failures), 'GITHUB_REPOSITORY': 'owner/repo', 'DISPATCH_RETRY_SECONDS': '0'}
            result = subprocess.run(['bash', str(SCRIPT), 'pages.yml'], env=env, capture_output=True, text=True)
            calls = (tmp / 'state.calls').read_text().splitlines()
            return result, calls

    def test_transient_api_error_is_retried_once_dispatched(self):
        result, calls = self.run_script(failures=2)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(calls, ['workflow run pages.yml --ref main --repo owner/repo'] * 3)

    def test_persistent_failure_still_fails_visibly_without_endless_retry(self):
        result, calls = self.run_script(failures=99)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(calls), 4)
        self.assertIn('Could not dispatch pages.yml', result.stdout)


if __name__ == '__main__':
    unittest.main()
