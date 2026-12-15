import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from backend.storage import Store
from backend.ingestion import run_ingestion


class SourceResilienceTests(unittest.TestCase):
    def test_failed_sibling_does_not_erase_successfully_fetched_new_news(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'config').mkdir()
            source = {'id': 'multi', 'name': 'Multi', 'language': 'en', 'channels': ['film'],
                      'source_type': 'media', 'homepage_url': 'https://example.org', 'enabled': True,
                      'access_status': 'reviewed', 'access_method': 'rss', 'adapter': 'rss',
                      'verified_at': '2026-10-14',
                      'feed_url': 'https://example.org/first',
                      'pages': [{'url': 'https://example.org/first'}, {'url': 'https://example.org/second'}]}
            (root / 'config/sources.json').write_text(json.dumps({'sources': [source]}))
            store = Store(root / 'news.db')
            def fetch(url):
                if url.endswith('second'): raise HTTPError(url, 503, 'Unavailable', None, None)
                return b'<rss><channel><item><title>European Film Awards 2026 winners</title><link>https://example.org/awards</link></item></channel></rss>'
            with patch('backend.ingestion.ROOT', root):
                result = run_ingestion(store, fetcher=fetch)[0]
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(result['inserted'], 1)
            self.assertEqual(len(store.dataset('live')['content']), 1)
            state = next(s for s in store.source_status() if s['id'] == 'multi')
            self.assertEqual(state['last_run']['status'], 'failed')
            self.assertEqual(state['last_run']['inserted_count'], 1)
            self.assertIsNone(state['last_success_at'])

    def test_closed_season_does_not_repeat_last_day_or_fabricate_a_run(self):
        source = {'id':'season','name':'Programme','language':'en','channels':['film'],
                  'homepage_url':'https://example.org','feed_url':'https://example.org/season',
                  'adapter':'bfi_programme','access_status':'reviewed','source_type':'official',
                  'access_method':'public_page','enabled':True,'verified_at':'2020-10-01','timezone':'Europe/London','season_end':'2020-10-10'}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'config').mkdir()
            (root/'config/sources.json').write_text(json.dumps({'sources':[source]}))
            store = Store(root/'news.db')
            with patch('backend.ingestion.ROOT',root):
                result = run_ingestion(store,fetcher=lambda url: self.fail(url))
            self.assertEqual(result[0]['reason'],'season_ended')
            self.assertIsNone(next(s for s in store.source_status() if s['id']=='season')['last_success_at'])

    def test_coverage_distinguishes_missing_bodies_and_undated_web_inventory(self):
        from backend.source_contribution import contribution
        source = {'id':'sample','enabled':True,'adapter':'rss','source_type':'media'}
        rows = [dict(id=str(i),source_id='sample',title_original='title '+str(i),
                     published_at='2026-12-09T00:00:00Z',article_status='partial',article_blocks_json='[{}]') for i in range(12)]
        state = {'id':'sample','last_success_at':'2026-12-10T00:00:00Z'}
        snapshot = {'content':rows+[dict(id='nodate',source_id='sample')], 'source_status':[state],
                    'snapshot_at':'2026-12-10T00:00:00Z'}
        result = contribution(snapshot,{'sources':[source]}, {}, {})['sources'][0]
        self.assertEqual((result['partial_bodies'],result['collected_bodies'],result['undated_inventory']), (12,0,1))
        self.assertEqual(result['action'],'check_partial_text')
        self.assertEqual(result['list_check'],'not_checked')
        self.assertTrue(source['enabled'])
