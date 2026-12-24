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
    batch = ['workflow run autotranslate.yml --ref main --repo owner/repo']
    later = ['workflow run translation-continue.yml --ref main --repo owner/repo -f wait_seconds=600']

    def dispatched(self, runs, *arguments):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'gh').write_text(FAKE_GH)
            (tmp / 'gh').chmod(0o755)
            (tmp / 'calls').touch()
            env = {**os.environ, 'PATH': f'{tmp}:{os.environ["PATH"]}', 'CALLS': str(tmp / 'calls'), 'GITHUB_RUN_ID': '77',
                   'RUNS': '' if runs is None else json.dumps({'workflow_runs': runs}), 'CONTINUE_RETRY_SECONDS': '0',
                   'GITHUB_REPOSITORY': 'owner/repo', 'DISPATCH_RETRY_SECONDS': '0'}
            result = subprocess.run(['bash', str(ROOT / 'scripts/continue_translation.sh'), *arguments],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return (tmp / 'calls').read_text().splitlines()

    def test_starts_one_batch_when_no_data_writer_waits(self):
        for arguments in ((), ('--patient',)):
            self.assertEqual(self.dispatched([], *arguments), self.batch)
            # Its own run, finished runs and workflows outside the lock do not count.
            self.assertEqual(self.dispatched([run('autotranslate.yml', 'in_progress', 77), run('refresh.yml', 'completed'),
                                              run('pages.yml', 'queued'), run('translation-continue.yml', 'in_progress')],
                                             *arguments), self.batch)

    def test_busy_data_writer_goes_first_and_the_chain_is_kept(self):
        for name in ('refresh.yml', 'cleanup.yml', 'translations.yml'):
            self.assertEqual(self.dispatched([run(name, 'pending')]), self.later, name)
            # The patient worker gives up quietly instead of cancelling that run.
            self.assertEqual(self.dispatched([run(name, 'in_progress')], '--patient'), [], name)
        self.assertEqual(self.dispatched(None), self.later)
        self.assertEqual(self.dispatched(None, '--patient'), [])

    def test_a_second_batch_is_never_queued(self):
        waiting = [run('autotranslate.yml', 'pending'), run('refresh.yml', 'in_progress')]
        self.assertEqual(self.dispatched(waiting), [])
        self.assertEqual(self.dispatched(waiting, '--patient'), [])

    def test_every_workflow_of_the_data_lock_is_listed(self):
        script = (ROOT / 'scripts/continue_translation.sh').read_text()
        for path in (ROOT / '.github/workflows').glob('*.yml'):
            if 'cultural-news-data-write' in path.read_text():
                self.assertIn('"' + path.name + '"', script)


if __name__ == '__main__':
    unittest.main()
