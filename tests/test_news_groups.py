import unittest

from backend.news_groups import news_groups
from backend.presentation import browser_snapshot


def article(identifier, title, **fields):
    return {'id': identifier, 'kind': 'news', 'channel': 'art', 'title_original': title,
            'published_at': '2026-11-27T10:20:17+00:00', 'source_id': identifier,
            'canonical_url': f'https://example.org/{identifier}', **fields}


class NewsGroupTests(unittest.TestCase):
    def test_editions_cross_languages_and_leave_updates_and_other_editions_separate(self):
        rows = [
            article('en', 'Hoor Al-Qasimi Appointed Curator of 2028 Venice Biennale'),
            article('ja', '第62回ヴェネツィア・ビエンナーレのキュレーターに、フール・アル・カシミが就任'),
            article('africa', 'Hoor Al Qasimi Appointed Curator of the 62nd Venice Biennale'),
            article('it', 'Biennale Arte 2028: Hoor Al Qasimi è stata nominata curatrice della 62ª edizione'),
            article('interview', 'Interview: Hoor Al-Qasimi Appointed Curator of 2028 Venice Biennale'),
            article('pavilion', '2028 Venice Biennale Appoints a Curator for the German Pavilion'),
            article('update', '2028 Venice Biennale curator resigns and a new curator is appointed'),
            article('architecture', 'Hoor Al-Qasimi Appointed Curator of 2028 Venice Architecture Biennale'),
            article('another-edition', 'Hoor Al-Qasimi Appointed Curator of 2030 Venice Biennale'),
            article('later', 'Hoor Al-Qasimi Appointed Curator of 2028 Venice Biennale',
                    published_at='2026-12-04T10:20:17+00:00'),
        ]
        result = browser_snapshot({'content': rows})
        self.assertEqual(len(result['content']), len(rows))
        group = result['content'][0]['news_group']
        self.assertTrue(all(row['news_group'] == group for row in result['content'][:4]))
        self.assertTrue(all('news_group' not in row for row in result['content'][4:]))
        self.assertTrue(all('news_group' not in row for row in rows))

    def test_same_publisher_url_and_word_variants_preserve_all_reading_ids(self):
        lead = 'Both versions announce the same curator and have the same published original lead.'
        rows = [
            article('old', 'Hoor Al-Qasimi Appointed Curator of Venice Biennale',
                    source_id='publisher', excerpt_original=lead),
            article('new', 'Hoor Al-Qasimi Appointed Curator for Venice Biennale',
                    source_id='publisher', excerpt_original=lead),
            article('alias', 'An updated title',
                    canonical_url='https://www.example.org/old/?utm_source=rss#article'),
            article('separate', 'New exhibition', canonical_url='https://example.org/old?edition=2'),
        ]
        self.assertEqual(news_groups(rows), {'old': 'alias', 'new': 'alias', 'alias': 'alias'})


class AnnouncementTests(unittest.TestCase):
    def test_result_has_one_slot_across_languages_not_jury_or_interview(self):
        rows = [
            article('a','Artist wins 2026 Turner Prize'),
            article('b','Künstler gewinnt Turner Prize 2026'),
            article('c','Artist wins the Turner Prize',source_id='tate-press',published_at=None,excerpt_original='27 Nov 2026'),
            article('jury','Turner Prize 2026 jury announced'),
            article('interview','Interview: Artist wins 2026 Turner Prize'),
            article('update','2026 Turner Prize winner wins a residency'),
            article('late','Artist wins 2026 Turner Prize',published_at='2026-12-12T09:00:00Z'),
        ]
        groups = news_groups(rows)
        self.assertEqual(set(groups),{'a','b','c'})
        self.assertEqual(len(set(groups.values())),1)
        self.assertIsNone(rows[2]['published_at'])

    def test_sundance_sections_updates_and_years_stay_separate(self):
        titles = ['Sundance 2027 lineup unveiled','2027 Sundance announces feature film and episodic program',
                  'Sundance 2027 announces short film program','Sundance 2027 adds films to lineup',
                  '2028 Sundance lineup revealed','Sundance lineup unveiled','Sundance London 2027 lineup',
                  'Sundance 2027 New Frontier program announced']
        groups = news_groups([article(str(i), title, channel='film') for i,title in enumerate(titles)])
        self.assertEqual(set(groups), {'0','1'})

    def test_nominations_versus_awards_and_commentary(self):
        from backend.news_signals import development
        from backend.frontpage import frontpage_signals
        def signal(title):
            return development(article('f',title,channel='film'))
        self.assertEqual(signal('Golden Globes 2027: todas las nominaciones')['story'],'globes:nominations')
        self.assertEqual(signal('Golden Globes 2027 winners list')['story'],'globes:awards')
        self.assertIsNone(signal('Golden Globes predictions: full list of nominations'))
        self.assertIsNone(signal('Cannes Directors’ Fortnight lineup announced'))
        self.assertNotEqual(frontpage_signals(article('a','AlMusalla Prize Jury Announced'),{})['category'],'outcome')
        self.assertNotEqual(frontpage_signals(article('b','Cinema raises funds to reopen shuttered theater'),{})['category'],'major')

    def test_importance_needs_current_development_not_a_director_bio(self):
        from backend.priority import classify
        self.assertEqual(classify(article('a','2027 Sundance lineup announced',channel='film'))['importance'],'high')
        self.assertNotEqual(classify(article('b','Cannes winner reveals new project',channel='film'))['importance'],'high')
