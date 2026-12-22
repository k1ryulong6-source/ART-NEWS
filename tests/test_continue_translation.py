import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE_GH = '''#!/usr/bin/env bash
if [ "$1" = api ]; then
  [ -n "$RUNS" ] || exit 1
  printf '%s' "$RUNS"
else
  echo "$*" >> "$CALLS"
fi
'''


def run(name, status, identifier=1):
    return {'id': identifier, 'status': status, 'path': '.github/workflows/' + name}


class ContinueTranslationTest(unittest.TestCase):
    def dispatched(self, runs):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'gh').write_text(FAKE_GH)
            (tmp / 'gh').chmod(0o755)
            (tmp / 'calls').touch()
            env = {**os.environ, 'PATH': f'{tmp}:{os.environ["PATH"]}', 'CALLS': str(tmp / 'calls'), 'GITHUB_RUN_ID': '77',
                   'RUNS': '' if runs is None else json.dumps({'workflow_runs': runs}),
                   'GITHUB_REPOSITORY': 'owner/repo', 'DISPATCH_RETRY_SECONDS': '0'}
            result = subprocess.run(['bash', str(ROOT / 'scripts/continue_translation.sh')], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return (tmp / 'calls').read_text().splitlines()

    def test_starts_one_batch_when_no_data_writer_waits(self):
        expected = ['workflow run autotranslate.yml --ref main --repo owner/repo']
        self.assertEqual(self.dispatched([]), expected)
        # Its own run, finished runs and workflows outside the lock do not count.
        self.assertEqual(self.dispatched([run('autotranslate.yml', 'in_progress', 77), run('refresh.yml', 'completed'),
                                          run('pages.yml', 'queued'), run('translation-continue.yml', 'in_progress')]), expected)

    def test_never_replaces_a_waiting_data_writer_or_acts_on_an_unknown_queue(self):
        for name in ('refresh.yml', 'cleanup.yml', 'autotranslate.yml', 'translations.yml'):
            self.assertEqual(self.dispatched([run(name, 'pending')]), [], name)
        self.assertEqual(self.dispatched(None), [])

    def test_every_workflow_of_the_data_lock_is_listed(self):
        script = (ROOT / 'scripts/continue_translation.sh').read_text()
        for path in (ROOT / '.github/workflows').glob('*.yml'):
            if 'cultural-news-data-write' in path.read_text():
                self.assertIn('"' + path.name + '"', script)


if __name__ == '__main__':
    unittest.main()
