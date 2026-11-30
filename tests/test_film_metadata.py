import json
import unittest
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from backend.film_metadata import MovieLookup, calendar_with_films, film_key, page_movie, parse_douban_awards, refresh_metadata, wikidata_matches


def event(identifier, **fields):
    return {'id': identifier, 'title_original': '天国の日々 4K', 'event_type': 'cinema_screening',
            'evidence_url': 'https://www.shin-bungeiza.com/schedule#d2026-11-25-1', 'start_date': '2026-11-29',
            'country': 'JP', **fields}


def entity(label, year, subject, movie):
    def claim(value):
        return {'mainsnak': {'datavalue': {'value': value}}}
    return {'labels': {'en': {'value': label}}, 'claims': {
        'P577': [claim({'time': f'+{year}-01-01T00:00:00Z'})], 'P4529': [claim(subject)], 'P4947': [claim(movie)]
    }}


class FilmMetadataTests(unittest.TestCase):
    def test_known_work_shares_translated_synopsis_and_ignores_other_news(self):
        url = 'https://eiga.com/movie/123/'
        release = {**event('release'), 'event_type':'cinema_release', 'evidence_url':url}
        slot = event('session', programme_url=url)
        identifier = 'live-' + 'a'*24
        blocks = [{'type':'paragraph','text':'公開のお知らせ'}, {'type':'heading','text':'解説・あらすじ'},
                  {'type':'paragraph','text':'仕事を失った写真家が故郷に戻り、祖父が残した写真を手がかりに、遠く離れて暮らす人々を訪ねていく。'},
                  {'type':'heading','text':'スタッフ・キャスト'}]
        translated = [*blocks[:2], {'type':'paragraph','text':'失业的摄影师回到故乡，他以祖父留下的旧照片为线索，去探访那些散居各地的人。'}, blocks[-1]]
        article = {'id':identifier, 'source_id':'eiga-com', 'canonical_url':url, 'language':'ja',
                   'article_blocks_json':json.dumps(blocks), 'editorial_status':'translated', 'editorial_blocks_json':json.dumps(translated)}
        calendar = {'items':[slot]}
        metadata = {'records':{}}
        links = [{'content_id':identifier, 'event_id':'release'}]
        result = calendar_with_films([release], articles=[article], links=links, calendar=calendar, metadata=metadata)
        key = result['films']['release']['profile_id']
        self.assertEqual(key,result['films']['session']['profile_id'])
        self.assertEqual(result['profiles'][key]['text'],translated[2]['text'])
        self.assertEqual(result['profiles'][key]['article_id'],identifier)
        unrelated = calendar_with_films([release], articles=[{**article,'canonical_url':'https://eiga.com/movie/456/'}],
                                        links=links, calendar=calendar, metadata=metadata)
        self.assertEqual(unrelated['profiles'], {})

    def test_eiga_profiles_only_use_the_matched_synopsis_and_director_role(self):
        row = {**event('release'),'title_original':'同じ映画'}
        url = 'https://eiga.com/movie/123/'
        sample = '''<h1>同じ映画</h1><section class="txt-block"><h2>解説・あらすじ</h2>
        <p>仕事を失った写真家が故郷に戻り、祖父が残した写真を手がかりに遠く離れて暮らす人々を訪ねていく。</p>
        <p class="data">2026年製作／83分／G／日本</p></section>
        <dl class="movie-staff"><dt>監督</dt><dd>監督の名前</dd><dt>撮影</dt><dd>別の人</dd></dl>'''
        profile = page_movie(row,BeautifulSoup(sample,'html.parser'),url)['profile']
        self.assertEqual((profile['directors'],profile['year'],profile['runtime_minutes']), (['監督の名前'],2026,83))
        self.assertNotIn('2026年製作',profile['text'])
        self.assertNotIn('profile',page_movie({**row,'title_original':'別の映画'},BeautifulSoup(sample,'html.parser'),url))

    def test_eiga_stream_credits_exclude_platform_text_and_default_poster(self):
        row = {'title_original':'同じ映画'}
        page = 'https://eiga.com/movie/123/'
        html = '''<div class="poster-img"><img src="https://media.eiga.com/images/assets/no_poster_image.png"></div>
        <div class="hero-img"><img src="https://media.eiga.com/images/movie/123/still.jpg" alt="同じ映画"></div>
        <p class="data">2026年製作／日本 原題：Film Name 配信：Netflix 配信開始日：2026年12月1日</p>'''
        result = page_movie(row,BeautifulSoup(html,'html.parser'),page)
        self.assertFalse(result.get('poster_url'))
        self.assertEqual(result['original_title'],'Film Name')
        self.assertEqual(result['artwork_kind'],'still')

    def test_venue_credits_distinguish_production_year_from_the_restoration_schedule(self):
        soup = BeautifulSoup('''<div id="d2026-11-25-1"><img src="/photo/one-p.jpg"></div>
        <div class="schedule-content"><div class="schedule-content-txt"><p class="nihon-date">
        <a href="/film">天国の日々 4K</a> <small>（1978・米/94分）監督：テレンス・マリック</small>
        </p></div></div>''', 'html.parser')
        row = event('screening')
        result = page_movie(row, soup, row['evidence_url'])
        self.assertEqual(result['year'], 1978)
        self.assertEqual(result['poster_url'], 'https://www.shin-bungeiza.com/photo/one-p.jpg')
        self.assertEqual(result['poster_source_url'], row['evidence_url'])

    def test_douban_identifier_disambiguates_homonyms_before_attaching_posters(self):
        candidates = {'Q1': entity('Warm Current', 1939, '3052709', '1'),
                      'Q2': entity('Warm Current', 1957, '4127259', '2')}
        self.assertEqual(wikidata_matches(candidates, 'Warm Current'), {})
        cross_reference = wikidata_matches(candidates, 'Warm Current', 1939)
        self.assertEqual(cross_reference['id'], '3052709')

        class Lookup(MovieLookup):
            def source_facts(self, row):
                return {'year': 1939, 'poster_url': 'https://example.org/poster.jpg'}
            def wikidata(self, title, year):
                return cross_reference
            def douban(self, title):
                return {'4127259': '同名片', '3052709': '暖流'}, 'https://m.douban.com/search?query=Warm+Current'

        row = event('classic', title_original='Warm Current')
        result = Lookup().resolve(row)
        self.assertEqual(result['title_zh'], '暖流')
        self.assertTrue(result['douban_url'].endswith('/3052709/'))

    def test_shared_venue_paragraph_matches_the_second_film_and_programme_art_carries_no_title(self):
        page = 'https://www.shin-bungeiza.com/schedule#d2026-11-16-1'
        soup = BeautifulSoup('''<div id="d2026-11-16-1"><div class="schedule-box-img">
          <img src="/photo/2026-11-16-1-01-p.jpg"><img src="/photo/2026-11-16-1-02-p.jpg">
          </div></div><div class="schedule-content">
          <div class="schedule-content-img"><img src="/photo/2026-11-16-1-02-s1.jpg"></div>
          <p class="nihon-date"><a href="/film1">あるじ</a><small>（1925・デンマーク/107分）</small><br/>
          <a href="/film2">吸血鬼</a><small>（1931・仏=独/74分）</small></p>
          <div class="schedule-program"><p>2本セット ドライヤー</p></div></div>''', 'html.parser')
        second = page_movie(event('second', title_original='吸血鬼'), soup, page)
        self.assertEqual(second['year'], 1931)
        self.assertTrue(second['poster_url'].endswith('02-p.jpg'))
        self.assertTrue(second['artwork_url'].endswith('02-s1.jpg'))
        self.assertEqual(second['artwork_kind'], 'still')
        programme = event('programme', title_original='2本セット ドライヤー')
        facts = page_movie(programme, soup, page)
        self.assertEqual(facts['artwork_kind'], 'programme')
        self.assertNotIn('poster_url', facts)
        metadata = {'records': {film_key(programme, include_programmes=True): facts}}
        published = calendar_with_films(calendar={'items': [programme]}, metadata=metadata)
        self.assertEqual(published['films']['programme'], facts)
        self.assertIsNone(film_key(programme))

    def test_theatre_programme_date_binds_two_remakes_to_distinct_showtimes(self):
        suffix = ('<ul class="films" id="id1"><li><h3>『暖流（94分／35mm）』</h3></li>'
                  '<li class="img"><img src="http://www.cinemavera.com/files/warm.jpg"></li>'
                  '<li class="txt">公開：1957年</li></ul>')
        current = BeautifulSoup('<ul class="subject"><li class="schedule">2026/11/21 ～ 2026/12/18</li></ul>' + suffix, 'html.parser')
        url = 'https://www.cinemavera.com/programs.html'
        same = event('early', title_original='暖流', source_id='cinema-vera', start_date='2026-12-10')
        later = {**same, 'id': 'late', 'start_date': '2026-12-20'}
        movie = page_movie(same, current, url)
        self.assertEqual(movie['year'], 1957)
        self.assertEqual(movie['artwork_url'], 'https://www.cinemavera.com/files/warm.jpg')
        self.assertEqual(movie['artwork_source_url'], url+'#id1')
        self.assertEqual(page_movie(later, current, url), {})
        self.assertNotEqual(film_key(same), film_key(later))

    def test_unsure_results_never_replace_original_and_retry_preserves_verified_records(self):
        class Lookup(MovieLookup):
            def source_facts(self, row): return {}
            def wikidata(self, title, year): return {}
            def douban(self, title): return {'1': '同名甲', '2': '同名乙'}, 'https://m.douban.com/search'

        row = event('first')
        second = event('second', start_date='2026-11-30')
        bundle = event('double', title_original='2本セット ガイバー+ガイバー')
        saved = {film_key(row): {'title_zh': '天堂之日', 'douban_id': '1293232', 'checked_at': '2026-11-15T00:00:00+00:00'}}
        self.assertNotIn('title_zh', Lookup().resolve(row))
        initial = {'items': [row, second, bundle]}
        result = refresh_metadata(initial, [], {'records': saved}, instant=datetime(2026, 11, 28, tzinfo=timezone.utc), lookup=Lookup())
        public = calendar_with_films(calendar=initial, metadata=result)
        self.assertEqual(public['films']['first']['title_zh'], '天堂之日')
        self.assertEqual(public['films']['first'], public['films']['second'])
        self.assertNotIn('double', public['films'])
        self.assertEqual(result['report']['works'], 1)

    def test_catalogue_id_shares_douban_title_across_release_and_showings(self):
        url = 'https://eiga.com/movie/123/'
        release = event('release', title_original='長い題名', evidence_url=url, event_type='cinema_release')
        showing = {'id': 'showing', 'title_original': '別の表記', 'event_type': 'cinema_release', 'evidence_url': url}
        slot = event('slot', title_original='長い題名 改訂版', programme_url=url)
        remake = event('remake', title_original='長い題名', programme_url='https://eiga.com/movie/234/')
        match = {'title_zh': '对应片名', 'douban_id': '12345', 'douban_url': 'https://movie.douban.com/subject/12345/'}
        calendar = {'items': [release, slot, remake], 'now_showing': [showing]}
        result = calendar_with_films(calendar=calendar, metadata={'records': {film_key(release): match}})
        self.assertEqual(result['films']['showing'], match)
        self.assertEqual(result['films']['slot'], match)
        self.assertNotIn('remake', result['films'])

        conflict = {**match, 'douban_id': '23456', 'title_zh': '另一版本'}
        records = {film_key(release): match, film_key(slot): conflict}
        result = calendar_with_films(calendar=calendar, metadata={'records': records})
        self.assertNotIn('showing', result['films'])

    def test_title_queue_prioritizes_releases_and_includes_undated_catalogue(self):
        old_check = '2026-11-28T01:00:00+00:00'
        poster = 'https://example.org/poster.jpg'
        soon = event('soon', title_original='Upcoming', event_type='cinema_release',
                     evidence_url='https://eiga.com/movie/12/', poster_url=poster, start_date='2026-12-03')
        slot = event('slot', title_original='Upcoming (Japanese Release)', programme_url='https://eiga.com/movie/12/')
        showing = {'id': 'showing', 'title_original': 'In cinema', 'event_type': 'cinema_release',
                   'evidence_url': 'https://eiga.com/movie/13/', 'poster_url': poster}
        missing_art = event('art', title_original='Already matched', event_type='cinema_release')

        class Lookup(MovieLookup):
            def resolve(self, row, **options):
                if options['verify_title']:
                    subject = '14' if row['id'] == 'soon' else '15'
                    return {'title_zh': '中文片名', 'douban_id': subject}
                raise AssertionError('a missing poster outranked unmapped titles')

        calendar = {'items': [missing_art, soon, slot], 'now_showing': [showing]}
        previous = {'records': {
            film_key(soon): {'checked_at': old_check},
            film_key(missing_art): {'title_zh': '已有片名', 'douban_id': '16'},
        }}
        batch = refresh_metadata(calendar, [], previous, limit=2, lookup=Lookup(),
                                 instant=datetime(2026, 11, 29, tzinfo=timezone.utc))
        self.assertEqual(batch['report']['title_matches_this_run'], 2)
        self.assertEqual(batch['report']['now_showing_with_douban_title'], 1)
        films = calendar_with_films(calendar=calendar, metadata=batch)['films']
        self.assertEqual(films['slot']['douban_id'], films['soon']['douban_id'])

    def test_bilingual_original_and_year_are_checked_against_douban(self):
        class Lookup(MovieLookup):
            def source_facts(self, row):
                return {'original_title': '原製片名 Sample Film', 'year': 2026, 'identity_source_url': row['evidence_url']}
            def wikidata(self, title, year):
                self.seen_title = title
                return {'tmdb': '12', 'year': year, 'source': 'https://www.wikidata.org/wiki/Q12'}
            def douban(self, title):
                return ({'1': '新片中文名'} if title == 'Sample Film 2026' else {'2': '同名旧片', '1': '新片中文名'}), title

        lookup = Lookup()
        result = lookup.resolve(event('sample', poster_url='https://example.org/poster.jpg'))
        self.assertEqual(lookup.seen_title, 'Sample Film')
        self.assertEqual(result['title_zh'], '新片中文名')
        self.assertEqual(result['match_source_url'], 'Sample Film 2026')

    def test_streaming_series_needs_matching_netflix_id_and_series_type(self):
        candidates = {key: entity('Same Title', year, subject, '42') for key, year, subject in (
            ('Q1', 2026, '1'), ('Q2', 2024, '2'), ('Q3', 2026, '3')
        )}
        for key, netflix_id, kind in (('Q1', '42', 'Q11424'), ('Q2', '42', 'Q5398426'), ('Q3', '43', 'Q5398426')):
            claims = candidates[key]['claims']
            claims['P1874'] = [{'mainsnak': {'datavalue': {'value': netflix_id}}}]
            claims['P31'] = [{'mainsnak': {'datavalue': {'value': {'id': kind}}}}]
        self.assertEqual(wikidata_matches(candidates, 'Same Title', 2026, series=True, netflix_id='42')['id'], '2')
        self.assertEqual(wikidata_matches(candidates, 'Same Title', 2026, netflix_id='42')['id'], '1')
        self.assertEqual(wikidata_matches(candidates, 'Same Title', 2026, series=True, netflix_id='44'), {})
        self.assertEqual(wikidata_matches(candidates, 'Same Title', 2026, series=True, netflix_id='42', season=2), {})

    def test_douban_source_failure_leaves_title_eligible(self):
        row = event('blocked', title_original='Unresolved Film', poster_url='https://example.org/poster.jpg')

        class Lookup(MovieLookup):
            def source_facts(self, row): return {}
            def wikidata(self, title, year): return {}
            def douban(self, title): return {}, None

        result = refresh_metadata({'items': [row]}, [], {'records': {}},
                                  instant=datetime(2026, 11, 29, tzinfo=timezone.utc), lookup=Lookup())
        self.assertEqual(result['report']['title_deferred_this_run'], 1)
        self.assertEqual(result['report']['title_attempts_this_run'], 0)
        record = result['records'][film_key(row)]
        self.assertNotIn('title_lookup_failed', record)
        self.assertNotIn('title_checked_at', record)

    def test_wikidata_can_supply_the_title_attached_to_the_douban_statement(self):
        work = entity('Example Film', 2026, '123', '456')
        work['claims']['P4529'][0]['qualifiers'] = {
            'P1810': [{'datavalue': {'value': '例子电影 Example Film (2026)'}}],
        }
        work['labels']['zh'] = {'value': '另一种译名'}
        reference = wikidata_matches({'Q1': work}, 'Example Film', 2026)
        match = MovieLookup().match_title(['Example Film'], 2026, reference)
        self.assertEqual(match['title_zh'], '例子电影')
        self.assertEqual(match['match_source_url'], 'https://www.wikidata.org/wiki/Q1#P4529')

    def test_awards_match_before_the_per_film_budget_and_survive_source_failure(self):
        url = 'https://movie.douban.com/awards/tiff/50/nominees'
        page = '''<h1>第50届多伦多国际电影节 (2025)的获奖名单</h1><div class="r_main">
          <a href="https://movie.douban.com/subject/36990045/">蓝鹭 Blue Heron</a>
          <a href="https://other.example/subject/1/">错误的来源 Blue Heron</a></div>'''.encode()
        self.assertEqual(parse_douban_awards(page, 2026), [])
        row = event('blue', title_original='ブルーヘロン', programme_url='https://eiga.com/movie/212/')
        row_record = {'original_title': 'Blue Heron', 'year': 2025, 'identity_source_url': row['programme_url']}
        remake = event('remake', title_original='ブルーヘロン', programme_url='https://eiga.com/movie/312/')
        calendar = {'items': [row, remake]}
        records = {film_key(row): row_record, film_key(remake): {**row_record, 'year': 2010}}
        sources = [{'url': url, 'year': 2025}]
        instant = datetime(2026, 11, 30, tzinfo=timezone.utc)

        class Lookup(MovieLookup):
            def get(self, address):
                self.asserted_url = address
                return page

        result = refresh_metadata(calendar, [], {'records': records}, limit=0, instant=instant,
                                  lookup=Lookup(), award_sources=sources)
        public = calendar_with_films(calendar=calendar, metadata=result)
        self.assertEqual(public['films']['blue']['title_zh'], '蓝鹭')
        self.assertEqual(public['films']['blue']['match_source_url'], url)
        self.assertNotIn('title_zh', public['films']['remake'])
        self.assertEqual(result['report']['award_matches_this_run'], 1)

        class Unavailable(MovieLookup):
            def get(self, address): return b''

        result = refresh_metadata(calendar, [], {'records': records, 'douban_awards': result['douban_awards']},
                                  limit=0, instant=datetime(2026, 12, 9, tzinfo=timezone.utc),
                                  lookup=Unavailable(), award_sources=sources)
        self.assertEqual(result['records'][film_key(row)]['title_zh'], '蓝鹭')
        self.assertEqual(result['report']['award_pages_refreshed'], 0)

    def test_award_ambiguity_and_series_do_not_create_matches(self):
        url = 'https://movie.douban.com/awards/tiff/50/nominees'
        instant = datetime(2026, 11, 30, tzinfo=timezone.utc)
        lookup = MovieLookup()
        entries = [('1', '蓝鹭 Blue Heron'), ('2', '另一部蓝鹭 Blue Heron')]
        source = {'year': 2025, 'url': url}
        facts = {'year': 2025, 'original_title': 'Blue Heron', 'identity_source_url': 'https://eiga.com/movie/1/'}
        seen = {'year': 2025, 'checked_at': instant.isoformat()}
        lookup.load_awards([source], {url: {**seen, 'entries': entries}}, instant)
        self.assertFalse(lookup.award_title(event('film'), facts))
        lookup.load_awards([source], {url: {**seen, 'entries': entries[:1]}}, instant)
        self.assertFalse(lookup.award_title(event('series', streaming_format='series'), facts))
        self.assertFalse(lookup.award_title(event('film'), {**facts, 'douban_id': '2'}))
