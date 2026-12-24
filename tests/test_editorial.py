import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from backend.editorial import ContextTranslator, checked_result, run_editorial, rules
from backend.storage import Store
from backend.ingestion import content_record
from backend.articles import collect_articles


class EditorialTests(unittest.TestCase):
    def setUp(self):
        current_rules=rules(); legacy=patch("backend.editorial.rules",return_value={**current_rules,"quality_mode":"reviewed"});legacy.start();self.addCleanup(legacy.stop)
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name)/'quality.db')
        self.source = {'id':'film-stage','name':'Film Stage','homepage_url':'https://thefilmstage.com',
                       'channels':['film'],'language':'en','source_type':'media','access_status':'reviewed',
                       'access_method':'rss','verified_at':'2026-10-13','enabled':True,'adapter':'rss'}
        self.store.register_sources([self.source])
        row = content_record(self.source,'Festival 2026','https://thefilmstage.com/festival',excerpt='Films and filmmakers.')
        self.store.ingest_records([row],[],[])
        body = 'The exhibition opens in 2026 and admission costs 600 yen. ' + 'A director discusses the relationship between images and memory. '*5
        collect_articles(self.store,1,getter=lambda url,source:('<div class="entry-content"><h2>A conversation</h2><p>'+body+'</p></div>',url))
        self.row=self.store.dataset('live')['content'][0]
        self.result={'title_zh':'2026年电影节','excerpt_zh':'电影与创作者。','blocks':[{'index':0,'text':'一场对话'},{'index':1,'text':'展览于2026年开幕，门票600日元。导演谈论影像与记忆之间的关系。'}],'notes':[]}

    def provider(self,rejected=False):
        expected=self.result
        def transport(payload):
            document=json.loads(payload['messages'][1]['content'])
            if 'original' in document:
                self.assertEqual(len(document['original']['blocks']),2)
                output={'approved':not rejected,'issues':['译名有待确认'] if rejected else [],'translation':expected}
            else:
                self.assertEqual(document['title_original'],'Festival 2026')
                self.assertIn('600',document['blocks'][1]['text'])
                self.assertIn('glossary',document['rules'])
                output=expected
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output)}}]}
        return ContextTranslator(model='draft-model',review_model='review-model',transport=transport)

    def test_draft_is_not_published_until_separate_review_passes_and_retry_resumes_it(self):
        p=self.provider();first=run_editorial(self.store,p,daily_limit=1)
        self.assertEqual(first['status'],'budget_exhausted')
        row=self.store.dataset('live')['content'][0];self.assertEqual(row['editorial_status'],'draft');self.assertIsNone(row['editorial_blocks_json'])
        second=run_editorial(self.store,p,daily_limit=3)
        self.assertEqual(second['reviewed'],1);self.assertEqual(second['calls'],1)
        row=self.store.dataset('live')['content'][0];self.assertEqual(row['article_text'],self.row['article_text'])
        self.assertEqual(row['editorial_model'],'draft-model');self.assertEqual(row['editorial_review_model'],'review-model')
        self.assertEqual(run_editorial(self.store,p,daily_limit=3)['calls'],0)
        snapshot=self.store.dataset('live');snapshot['editorial_usage']=[{'day':'2026-10-13','calls':9}]
        file=Path(self.tmp.name)/'saved.json';file.write_text(json.dumps(snapshot));self.store.restore_public_snapshot(file)
        with self.store.connect() as db:self.assertEqual(db.execute("SELECT calls FROM editorial_usage WHERE day='2026-10-13'").fetchone()[0],9)

    def test_rejected_review_never_exposes_a_ready_translation(self):
        result=run_editorial(self.store,self.provider(rejected=True),daily_limit=3)
        self.assertEqual(result['rejected'],1)
        row=self.store.dataset('live')['content'][0];self.assertEqual(row['editorial_status'],'rejected');self.assertIsNone(row['editorial_blocks_json'])

    def test_missing_paragraph_changed_number_or_untranslated_body_is_rejected(self):
        short=copy.deepcopy(self.result);short['blocks'].pop()
        with self.assertRaisesRegex(ValueError,'coverage'):checked_result(self.row,short)
        bad=copy.deepcopy(self.result);bad['blocks'][1]['text']='展览于2026年开幕，门票60日元。'
        with self.assertRaisesRegex(ValueError,'numbers'):checked_result(self.row,bad)
        bad=copy.deepcopy(self.result);bad['blocks'][1]['text']=json.loads(self.row['article_blocks_json'])[1]['text']
        with self.assertRaisesRegex(ValueError,'not_translated'):checked_result(self.row,bad)

    def test_source_change_during_review_cannot_publish_stale_translation(self):
        provider=self.provider();review=provider.review
        def changed(row,draft):
            with self.store.connect() as db:db.execute("UPDATE content SET article_hash='changed' WHERE id=?",(row['id'],))
            return review(row,draft)
        provider.review=changed
        self.assertEqual(run_editorial(self.store,provider,daily_limit=3)['changed_during_request'],1)
        self.assertIsNone(self.store.dataset('live')['content'][0]['editorial_blocks_json'])

    def test_missing_credentials_does_not_fall_back_to_google_or_disable_sources(self):
        with patch.dict('os.environ',{'EDITORIAL_PROVIDER':'openai-compatible','EDITORIAL_API_KEY':''}):result=run_editorial(self.store)
        self.assertEqual(result['status'],'not_configured')
        self.assertEqual(self.store.dataset('live')['content'][0]['article_text'],self.row['article_text'])
        self.assertEqual(len(self.store.dataset('live')['content']),1)

    def test_chatgpt_task_mode_needs_no_external_api_and_records_its_actual_mode(self):
        with patch.dict('os.environ',{'EDITORIAL_PROVIDER':'chatgpt-task','EDITORIAL_API_KEY':''}), patch('backend.editorial.ContextTranslator',side_effect=AssertionError('API must not be called')):
            result=run_editorial(self.store)
        self.assertEqual(result['status'],'chatgpt_task')
        with self.store.connect() as db:
            status=json.loads(db.execute("SELECT value FROM job_state WHERE id='last-editorial'").fetchone()[0])
        self.assertEqual(status['status'],'chatgpt_task')

    def test_direct_mode_spends_one_call_and_does_not_invoke_review(self):
        provider=self.provider()
        provider.review=lambda *args: (_ for _ in ()).throw(AssertionError('User opted out of review'))
        with patch('backend.editorial.rules',return_value={**rules(),'quality_mode':'direct-ai'}):
            result=run_editorial(self.store,provider,daily_limit=1)
        self.assertEqual(result['calls'],1);self.assertEqual(result['direct_translated'],1)
        row=self.store.dataset('live')['content'][0]
        self.assertEqual(row['editorial_status'],'translated');self.assertIsNone(row['editorial_review_model'])
        self.assertFalse(json.loads(row['editorial_review_json'])['approved'])


class NumbersPreservedTests(unittest.TestCase):
    def test_japanese_artwork_counts_do_not_invent_clock_minutes(self):
        from backend.editorial import numbers, numbers_preserved
        for source, translated in [('名品12点の作品', '12件名作'), ('15点を展示', '展出15幅作品'),
                                   ('展览精选了23点作品', '展览精选23件作品'), ('12点以上の絵画', '12幅以上的绘画')]:
            self.assertNotIn('0', numbers(source))
            self.assertTrue(numbers_preserved(source, translated))
        self.assertTrue(numbers_preserved('Opens at 12:00', '12点开幕'))
        self.assertFalse(numbers_preserved('Opens at 12:30', '12点开幕'))
        self.assertFalse(numbers_preserved('12 paintings and 0 sculptures', '12幅绘画'))

    def test_small_digit_matching_cannot_hide_larger_wrong_counts(self):
        from backend.editorial import numbers_preserved
        for source, translated in [('2 people', '十二人'), ('2 people', '第二十位'),
                                   ('1 work', '十一件作品'), ('10 works', '第十二件')]:
            self.assertFalse(numbers_preserved(source, translated))

    def test_conventional_chinese_renderings_count_as_preserved(self):
        from backend.editorial import numbers_preserved
        for source, translated in (('2人が出会った', '两人相遇'), ('Phase 01 – lectures', '第一阶段：讲座'),
                                   ('２つのシリーズ', '两个系列'), ('In the 1960s he', '在上世纪60年代，他'),
                                   ('1990年代の台湾', '20世纪90年代的台湾'), ('It made $4 million', '收入400万美元')):
            self.assertTrue(numbers_preserved(source, translated), source)

    def test_real_omissions_still_fail(self):
        from backend.editorial import numbers_preserved
        for source, translated in (('2人が出会った', '他们相遇了一次'), ('It made $4 million', '收入不错'),
                                   ('3 films', '一部电影'), ('in 2026', '在二〇二六年'),
                                   ('11 artists', '十一位艺术家'), ('the 1960s', '那个年代')):
            self.assertFalse(numbers_preserved(source, translated), source)

    def test_magnitudes_in_source_languages_match_equal_chinese_amounts(self):
        from backend.editorial import missing_numbers
        for source, translated in (
                ('It made $101.6m on 3,602 screens', '在3602块银幕上收入1.016亿美元'),
                ('worth $8.2bn, or $1.2tn', '价值82亿美元，即1.2万亿美元'), ('opened on $408.5k', '首周末40.85万美元'),
                ('$60 to $80 million', '6000万至8000万美元'), ('over $4 trillion', '超过4万亿美元'),
                ('a $40-million-budgeted film', '一部预算4000万美元的电影'),
                ('90 Millionen Tonträger', '9000万张唱片'), ('recaudó 40 millones de dólares', '收入4000万美元'),
                ('US$ 100 milhões', '1亿美元'), ('165 milioni di dollari', '1.65亿美元'), ('fino a 12mila dollari', '高达1.2万美元'),
                ('3,5 Millionen Besucher', '350万名观众'), ('en 3.602 salas', '在3602间影院'), ('1 200 000 euros', '120万欧元'),
                ('1億2000万円', '1.2亿日元'), ('55 万 5000 石', '55万5000石'), ('le 18 à 7.30pm', '18日晚上7点30分'),
                ('from 5 PM', '17:00起'), ('Filmfestival (11.-22.11.2026)', '电影节（2026年11月11日至22日）'),
                ('späten 1930er bis 1970er-Jahre', '20世纪30年代末至70年代'), ('nel 2013-14', '2013至2014年'),
                ('油彩12点、水彩3点', '油画12幅、水彩3幅'), ('2.3m copies', '230万册')):
            self.assertEqual(missing_numbers(source, translated), [], source)

    def test_set_phrases_carry_one_and_the_world_wars(self):
        from backend.editorial import numbers_preserved
        for source, translated in (('5点のうちの1点にすぎない', '只是5件作品之一'), ('史上最高額の絵画の1つ', '史上最贵的绘画之一'),
                                   ('第2次世界大戦中に没収', '二战期间被没收'), ("Peter Berg's WW2 drama", '彼得·伯格的二战剧情片')):
            self.assertTrue(numbers_preserved(source, translated), source)
        for source, translated in (('1 film', '几部电影'), ('2 films', '电影之一'), ('第2次世界大戦', '一战期间'), ('2 soldiers', '二战士兵')):
            self.assertFalse(numbers_preserved(source, translated), source)

    def test_wrong_magnitudes_are_still_rejected(self):
        from backend.editorial import numbers_preserved
        for source, translated in (
                ('a €230m transformation', '耗资230万欧元的改造'), ('$36 billion', '36亿美元'), ('£85.2m', '85.2万英镑'),
                ('40 millones de dólares', '40美元'), ('$80+ trillion', '80万美元'), ('3,5 Millionen', '35万'),
                ('en 3.602 salas', '在3间影院'), ('from 5 PM', '晚间开始'), ('1億2000万円', '1.2万日元'),
                ('May 19, 2026 in Cannes', '在戛纳举行')):
            self.assertFalse(numbers_preserved(source, translated), source)

    def test_number_guide_gives_the_finished_chinese_amount(self):
        from backend.editorial import number_guide, numbers_preserved
        literals, conversions = number_guide('In 2026 it made £85.2m, $36 billion and 1億2000万円 on 12 screens')
        self.assertEqual(literals, ['2026', '12'])
        self.assertEqual(conversions, {'85.2m': '8520万', '36 billion': '360亿', '1億2000万': '1.2亿'})
        for printed, shown in conversions.items():
            self.assertTrue(numbers_preserved('£' + printed, shown))

    def test_only_name_lists_and_unchanged_captions_may_stay_foreign(self):
        from backend.editorial import names_only
        self.assertTrue(names_only('Sunny Dancer – Bella Ramsey, Daniel Quinn-Toye, Ruby Stokes, Earl Cave, Conrad Khan, Jasmine Elcock'))
        self.assertTrue(names_only('Associazione Barriera Via Crescentino, 25 associazionebarriera.com @associazionebarriera +39 3465875407'))
        self.assertTrue(names_only('李鈺淇以動畫、裝置與繪畫為創作媒介，探究地方、記憶與身份如何構成。'))
        self.assertFalse(names_only('Kumari died on March 31, 1972, weeks after the film opened. Now the 4K restoration is back.'))
        self.assertFalse(names_only('前期展示の見どころの一つが、川合玉堂の作品3点です。'))
        row = {'title_original': 'Title', 'article_blocks_json': json.dumps([{'type': 'paragraph', 'text': "'Minotaur' Mubi"}])}
        result = {'title_zh': '标题', 'excerpt_zh': '', 'blocks': [{'index': 0, 'text': '《Minotaur》 Mubi'}]}
        self.assertEqual(checked_result(row, result)['blocks'][0]['text'], '《Minotaur》 Mubi')
        result['blocks'][0]['text'] = 'Minotaur, released by Mubi'
        with self.assertRaisesRegex(ValueError, 'block_not_chinese'):
            checked_result(row, result)
