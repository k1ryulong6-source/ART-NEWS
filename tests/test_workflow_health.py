import unittest
from datetime import datetime, timezone
from backend.workflow_health import stage_health, collection_needs_requeue


class WorkflowHealthTests(unittest.TestCase):
    def test_displaced_collection_requeues_without_duplicate_or_old_failure_retry(self):
        old = self.row(created='2026-10-15T00:00:00Z', updated='2026-10-15T00:30:00Z')
        cancelled = self.row(conclusion='cancelled', created='2026-10-15T01:45:00Z')
        self.assertTrue(collection_needs_requeue(cancelled, [cancelled, old]))
        active = self.row(status='pending', conclusion=None, created='2026-10-15T01:50:00Z')
        self.assertFalse(collection_needs_requeue(cancelled, [active, cancelled, old]))
        for conclusion in ('success', 'failure'):
            newer = {**active, 'status': 'completed', 'conclusion': conclusion}
            self.assertFalse(collection_needs_requeue(cancelled, [newer, cancelled, old]))
        self.assertFalse(collection_needs_requeue(cancelled, []))

    def row(self, status='completed', conclusion='success', created='2026-10-15T01:00:00Z', updated='2026-10-15T01:30:00Z'):
        return {'id': created, 'status': status, 'conclusion': conclusion, 'created_at': created, 'updated_at': updated}

    def check(self, rows):
        return stage_health(rows, datetime(2026, 10, 15, 2, tzinfo=timezone.utc))

    def test_cancelled_pending_does_not_hide_actual_older_running_worker(self):
        queued = self.row(conclusion='cancelled', created='2026-10-15T01:45:00Z')
        active = self.row(status='in_progress', conclusion=None)
        report, issue = self.check([queued, active, self.row()])
        self.assertEqual(report['status'], 'running')
        self.assertEqual(report['active_run']['id'], active['id'])
        self.assertIsNone(issue)

    def test_worker_success_after_queue_cancellation_is_healthy(self):
        report, issue = self.check([self.row(conclusion='cancelled', created='2026-10-15T01:15:00Z'), self.row()])
        self.assertEqual(report['status'], 'healthy')
        self.assertIsNone(issue)

    def test_cancelled_queue_entry_with_recent_success_is_a_warning(self):
        report, issue = self.check([self.row(conclusion='cancelled', created='2026-10-15T01:45:00Z'), self.row()])
        self.assertEqual(report['status'], 'healthy')
        self.assertEqual(report['queue_warning'], 'latest_entry_cancelled')
        self.assertIsNone(issue)

    def test_cancelled_entry_cannot_hide_real_failure_or_six_hour_outage(self):
        cancelled = self.row(conclusion='cancelled', created='2026-10-15T01:45:00Z')
        report, issue = self.check([cancelled, self.row(conclusion='failure')])
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(issue, ':failed')
        report, issue = self.check([cancelled])
        self.assertEqual(report['status'], 'stale')
        self.assertEqual(issue, ':no_recent_success')
        old = self.row(created='2026-10-14T01:00:00Z', updated='2026-10-14T01:30:00Z')
        report, issue = self.check([cancelled, old])
        self.assertEqual(report['status'], 'stale')
        self.assertEqual(issue, ':no_recent_success')

    def test_real_failure_and_no_recent_success_are_not_hidden(self):
        report, issue = self.check([self.row(conclusion='failure'), self.row(status='in_progress', conclusion=None)])
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(issue, ':failed')
        report, issue = self.check([])
        self.assertEqual(report['status'], 'stale')
        self.assertEqual(issue, ':no_recent_success')

    def test_missing_schedule_needs_six_hours_and_confirmed_idle_success(self):
        from backend.workflow_health import collection_overdue
        now = datetime(2026,10,15,8,tzinfo=timezone.utc)
        old = self.row()
        self.assertTrue(collection_overdue([old],now))
        for rows in ([], [{}], [self.row(updated='2026-10-15T02:00:00Z')],
                     [self.row(conclusion='failure'),old], [self.row(conclusion='cancelled'),old],
                     [old,self.row(status='pending')],[self.row(updated='bad')]):
            self.assertFalse(collection_overdue(rows,now))

    def test_missed_schedule_dispatches_only_news_and_respects_active_writer(self):
        import json
        import os
        import runpy
        from io import BytesIO
        from pathlib import Path
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        for status in ('completed','queued','in_progress'):
            calls = []
            def fake(request, **kwargs):
                if request.data:
                    calls.append(json.loads(request.data))
                    response = BytesIO()
                    response.status = 204
                    return response
                row = self.row(status=status if 'autotranslate.yml' in request.full_url else 'completed',
                               updated='2001-10-15T00:00:00Z',created='2001-10-15T00:00:00Z')
                return BytesIO(json.dumps({'workflow_runs':[row]}).encode())
            with TemporaryDirectory() as directory:
                event = Path(directory)/'event.json'
                event.write_text('{}')
                env = {'GITHUB_EVENT_PATH':str(event),'GITHUB_EVENT_NAME':'schedule',
                       'GITHUB_TOKEN':'test','GITHUB_REPOSITORY':'example/test'}
                with patch.dict(os.environ,env), patch('urllib.request.urlopen',fake):
                    runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/recover_collection.py'))
            self.assertEqual(calls,[{'ref':'main','inputs':{'recovery_only':True}}] if status=='completed' else [])

    def test_failed_health_check_recovers_missed_collection_from_any_trigger(self):
        import json
        import os
        import runpy
        from io import BytesIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        script = str(Path(__file__).resolve().parents[1]/'scripts/recover_collection.py')
        for event_name, conclusion, expected in (('workflow_dispatch', 'failure', True),
                                                  ('workflow_run', 'failure', True),
                                                  ('workflow_dispatch', 'success', None)):
            calls = []
            def fake(request, **kwargs):
                if request.data:
                    calls.append(json.loads(request.data))
                    response = BytesIO()
                    response.status = 204
                    return response
                row = self.row(updated='2001-10-15T00:00:00Z', created='2001-10-15T00:00:00Z')
                return BytesIO(json.dumps({'workflow_runs': [row]}).encode())
            trigger = {'name': 'Check autonomous workflow health', 'event': event_name, 'conclusion': conclusion,
                       'head_branch': 'main', 'head_repository': {'full_name': 'example/test'}}
            with TemporaryDirectory() as directory:
                event = Path(directory)/'event.json'
                event.write_text(json.dumps({'workflow_run': trigger}))
                env = {'GITHUB_EVENT_PATH': str(event), 'GITHUB_EVENT_NAME': 'workflow_run',
                       'GITHUB_TOKEN': 'test', 'GITHUB_REPOSITORY': 'example/test'}
                with patch.dict(os.environ, env), patch('urllib.request.urlopen', fake):
                    if expected is None:
                        with self.assertRaises(SystemExit):
                            runpy.run_path(script)
                    else:
                        runpy.run_path(script)
            self.assertEqual(calls, [{'ref': 'main', 'inputs': {'recovery_only': True}}] if expected else [])
