import json
import unittest
from datetime import datetime, timezone

from backend.exhibition_assets import compact_list, detail_view, public_items, venue_directory, venue_reference
from backend.exhibition_priority import add_recommendations, collection, related_event
from backend.exhibition_signals import ARTISTS, VENUES, ArtistIndex, ReportIndex, VenueRegister, load_entries
from backend.exhibition_details import BODY_MEDIA_VERSION, _candidate_plan, parse_detail, pick_intro, read_details
from backend.exhibition_sources import date_range, museum_scan, observation, parse_official, tab_scan
from backend.exhibitions import config, merge_observations, read_catalog


class ExhibitionSourcesTests(unittest.TestCase):
    def test_art_navi_reader_retains_nested_and_line_break_prose_without_share_text(self):
        url = 'https://artexhibition.jp/exhibitions/20261125-AEJ1/'
        entry = {'source': 'artexhibition', 'url': url, 'title': '今日の展覧会'}
        html = '''<meta property="og:image" content="/share-logo.jpg"><main><article class="main-content">
        <header class="main-content-header"><h1 class="main-content-title">今日の展覧会</h1></header>
        <figure class="eyecatch"><img src="/exhibition.jpg"></figure>
        <p>展覧会の最初の段落です。<p>この段落が入れ子になっています。<br>最後の展示の説明です。</p></p>
        <div class="share"><p>Facebook に共有</p></div>
        <div class="official"><a href="https://venue.example.jp/exhibitions/1/">公式サイト</a></div></article></main>'''
        value = parse_detail(html, entry)
        self.assertEqual(value['status'], 'introduction')
        self.assertEqual(value['paragraphs'], ['展覧会の最初の段落です。', 'この段落が入れ子になっています。', '最後の展示の説明です。'])
        self.assertEqual(value['image'], 'https://artexhibition.jp/exhibition.jpg')
        self.assertEqual(value['official_url'], 'https://venue.example.jp/exhibitions/1/')
        with self.assertRaisesRegex(ValueError, 'detail_identity_changed'):
            parse_detail(html, {**entry, 'title': '別の展覧会'})
        with self.assertRaisesRegex(ValueError, 'exhibition_detail_not_public'):
            parse_detail('<script type="application/ld+json">{"isAccessibleForFree": false}</script>' + html, entry)

    def test_national_art_center_keeps_curatorial_sections_and_captions(self):
        entry = {'source': 'national-art-center', 'url': 'https://www.nact.jp/exhibition_special/2026/example/'}
        header = '<header><div class="outline"><p>カレンダー</p></div></header>'
        footer = '<footer><div class="outline"><p>公募展示室の貸出</p><p>プライバシーポリシー</p></div></footer>'
        main = '''<main><div id="contents" class="outline">
        <div class="title"><h2>展覧会タイトル</h2></div>
        <p>本展は近代の街頭広告を題材に、当時の印刷文化が広まった経緯を作品からたどります。</p>
        <div class="advertisement"><p>スポンサーのキャンペーン</p></div>
        <table class="arts"><tr><td><p>《街頭風景》1912年、石版画</p></td></tr></table>
        <figure><figcaption>第2章の展示風景</figcaption></figure>
        <p class="lnk3 icon"><a href="/more/">展覧会公式ウェブサイト</a></p>
        <div class="acc_list">
          <section class="acc_box"><a><h2>チケット・観覧料</h2></a><p>チケットの購入</p></section>
          <section class="acc_box"><a><h2>展示構成</h2></a><h3>第1章</h3><p>色彩の変化を比較します。</p></section>
          <section class="acc_box"><a><h2>開館20 周年記念情報</h2></a><p>記念商品のご案内</p></section>
        </div>
        <h2>関連イベント</h2><ul class="main_box"><li><p>講演会の申込み</p></li></ul>
        <footer><p>ウェブアクセシビリティ</p></footer>
        </div></main>'''
        self.assertEqual(parse_detail(header + main + footer, entry)['paragraphs'], [
            '本展は近代の街頭広告を題材に、当時の印刷文化が広まった経緯を作品からたどります。',
            '《街頭風景》1912年、石版画', '第2章の展示風景', '展示構成', '第1章', '色彩の変化を比較します。',
        ])
        with self.assertRaisesRegex(ValueError, 'exhibition_intro_structure_changed'):
            parse_detail(header + footer, entry)

    def test_national_art_center_pairs_artwork_with_its_full_caption(self):
        entry = {'source': 'national-art-center', 'url': 'https://www.nact.jp/exhibition_special/2026/example/'}
        html = '''<main><div id="contents" class="outline">
          <p>本展はルネサンス期の芸術家が肖像画に表した人間の個性に注目します。</p>
          <div class="main_v"><img src="/poster.jpg"></div>
          <table class="arts"><tr><td>
            <form class="mt-enclosure mt-enclosure-image"><img alt="file.jpg" src="../../media/artwork.jpg"></form>
            <br><p><span class="caption">女性の肖像<br>1490–1497年頃　油彩／板　63.5 × 44.5 cm</span><br>© Michel Urtado</p>
            <p>後期展示</p>
          </td></tr></table>
          <section><p>作品を比較して制作技法の特徴を紹介します。</p>
            <p><img src="../../media/detail.jpg"></p><p>特別展示の作品写真 © 国立新美術館</p></section>
          <div class="promo"><figure><img src="/promo.jpg"><figcaption>特設ショップ</figcaption></figure></div>
          <div class="acc_list"><section class="acc_box"><a><h2>ジュニアガイド</h2></a>
            <figure><img src="/guide.jpg"><figcaption>ダウンロード用ガイド</figcaption></figure>
          </section></div>
        </div></main>'''
        result = parse_detail(html, entry)
        blocks = result['blocks']
        self.assertEqual([block['type'] for block in blocks], ['paragraph', 'image', 'paragraph', 'paragraph', 'image'])
        self.assertEqual([block['url'] for block in blocks if block['type'] == 'image'], [
            'https://www.nact.jp/exhibition_special/media/artwork.jpg',
            'https://www.nact.jp/exhibition_special/media/detail.jpg',
        ])
        self.assertEqual(blocks[1]['caption'], '女性の肖像 1490–1497年頃 油彩／板 63.5 × 44.5 cm © Michel Urtado')
        self.assertEqual(blocks[2]['text'], '後期展示')
        self.assertEqual(result['paragraphs'].count(blocks[1]['caption']), 1)

    def test_exhibition_retains_captioned_body_figure_after_excluding_advertising(self):
        entry = {'source': 'artexhibition', 'url': 'https://artexhibition.jp/exhibitions/20261201-AEJ1/', 'title': '作品展'}
        html = '''<main><article class="main-content">
          <figure class="eyecatch"><img src="/poster.jpg"><figcaption>表紙</figcaption></figure>
          <div>展示の企画が始まった背景。<br>広告を題材にした作品も展示されます。</div>
          <figure><a href="/photo-large.jpg"><img data-src="/photo.jpg"></a><figcaption>展示風景 © 作家</figcaption></figure>
          <figure><img src="/sponsored.jpg"><figcaption>広告：スポンサーの告知</figcaption></figure>
          <figure data-ad-slot="1"><img src="/banner.jpg"><figcaption>お知らせ</figcaption></figure>
          <img src="/unlabelled-banner.jpg">
        </article></main>'''
        result = parse_detail(html, entry)
        self.assertEqual([block['url'] for block in result['blocks'] if block['type'] == 'image'], ['https://artexhibition.jp/photo.jpg'])
        self.assertIn('広告を題材にした作品も展示されます。', result['paragraphs'])
        self.assertNotIn('広告：スポンサーの告知', result['paragraphs'])
        self.assertNotIn('お知らせ', result['paragraphs'])
        self.assertEqual(result['body_media_version'], BODY_MEDIA_VERSION)

    def test_media_backfill_is_bounded_and_only_uses_the_same_html_source(self):
        today = '2026-12-01'
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        items, saved = [], {}
        for index in range(11):
            identifier = str(index)
            source = 'tokyo-art-beat' if index == 6 else 'artexhibition'
            url = f'https://example.org/{index}'
            evidence = [{'source': source, 'url': url, 'official': False},
                        {'source': 'national-art-center', 'url': f'https://example.jp/{index}', 'official': True}]
            items.append({'id': identifier, 'start_date': today, 'end_date': today, 'evidence': evidence})
            if index < 7:
                saved[identifier] = {'status': 'introduction', 'paragraphs': ['本文'], 'url': url, 'source': source}
        for index in ('0', '1', '2', '3'):
            saved[index]['body_media_version'] = BODY_MEDIA_VERSION
        jobs = _candidate_plan(items, saved, today, now, limit=5, per_host=3)
        self.assertEqual([(i, ev['url']) for i, ev in jobs['example.org'] if i in saved], [('4', 'https://example.org/4')])
        self.assertEqual(sum(map(len, jobs.values())), 5)
        self.assertTrue(all(len(rows) <= 3 for rows in jobs.values()))

    def test_tokyo_art_beat_keeps_intro_before_separate_related_events(self):
        entry = {'source': 'tokyo-art-beat', 'url': 'https://www.tokyoartbeat.com/events/-/example', 'title': '作品展'}
        first = '美術家が収集した写真と手紙から、街に残る記憶をたどります。関連イベントも開催されます。'
        second = '日常と作品の関係を考えます。'
        key = json.dumps({'name': 'EventDetail', 'props': {'slug': 'example'}})
        record = {'slug': 'example', 'eventName': entry['title'],
                  'description': f'{first}\n{second}\n[関連イベント]\nトークショー\n出席の予約'}
        payload = {'props': {'pageProps': {'fallback': {key: {'data': [record]}}}}}

        def page():
            return '<script id="__NEXT_DATA__">' + json.dumps(payload) + '</script>'

        self.assertEqual(parse_detail(page(), entry)['paragraphs'], [first, second])
        record['description'] = '[関連イベント]\n' + 'トークショーの出演者と予約の詳細。' * 4
        with self.assertRaisesRegex(ValueError, 'exhibition_intro_unavailable'):
            parse_detail(page(), entry)

    def test_dates_keep_unpublished_year_and_ambiguous_rollover_unknown(self):
        self.assertEqual(date_range('2026年11月25日（水）〜12月13日（日）'), ('2026-11-25', '2026-12-13'))
        self.assertEqual(date_range('2026年12月12日[土]–27日[日]'), ('2026-12-12', '2026-12-27'))
        self.assertEqual(date_range('2026.12.12 – 2027.01.13'), ('2026-12-12', '2027-01-13'))
        self.assertEqual(date_range('2026年12月12日〜1月13日'), ('2026-12-12', None))
        self.assertEqual(date_range('2026年12月12日〜翌年1月13日'), ('2026-12-12', '2027-01-13'))
        self.assertEqual(date_range('2027年1月 詳細未発表'), (None, None))
        self.assertEqual(date_range('12月12日〜12月27日'), (None, None))

    def test_national_directory_recognizes_empty_count_but_rejects_repeated_page(self):
        settings = {**config(), 'prefectures': [['13', '東京都', '东京', '关东'], ['36', '徳島県', '德岛', '四国']]}
        source = settings['directories']['internet-museum']
        card = '<div class="c-eventItem"><div class="c-eventItem_museum"><a href="/event/123">水彩コレクション展</a></div><p class="c-eventItem_event">会場 | 東京都</p><p class="c-eventItem_duration">2026年11月25日〜12月13日</p></div>'

        def get(url):
            if 'pref-36' in url:
                return '<title>徳島県の展覧会</title><div class="c-listHeader_col_contentSearch">全 0件</div>'
            return '<title>東京都の展覧会</title><div class="c-listHeader_col_contentSearch">全 21件</div>' + card

        items, report = museum_scan(source, settings, get)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['types'], ['painting'])
        self.assertTrue(report['prefectures']['36']['complete'])
        self.assertFalse(report['prefectures']['13']['complete'])
        self.assertIn('duplicate_pagination', report['prefectures']['13']['errors'])

    def test_capped_tab_catalogue_is_partitioned_by_verified_public_area_routes(self):
        settings = {**config(), 'tab_area_index': {'h1': '北海道', 't1': '東京都'}}
        source = settings['directories']['tokyo-art-beat']

        def item(slug, name, area):
            return {'slug': slug, 'eventName': '装置展示 ' + slug, 'scheduleStartsOn': '2026-11-01',
                    'scheduleEndsOn': '2026-12-07', 'categories': [{'fields': {'name': 'インスタレーション'}}],
                    'venue': {'fields': {'fullName': name + '画廊', 'localArea': {'fields': {'name': name}, 'sys': {'id': area}}}}}

        north = item('north/a', '北海道', 'h1')
        tokyo = item('tokyo/b', '東京都', 't1')
        supplement = item('north/local', '北海道', 'h1')

        def get(url):
            area = url.split('/')[-1] if 'localAreaId/' in url else None
            props = {'excludeClosed': True}
            if area:
                props['localAreaId'] = area
            data, total = ([north, tokyo], 3) if not area else ([north, supplement], 2) if area == 'h1' else ([tokyo], 1)
            payload = {'props': {'pageProps': {'fallback': {json.dumps({'name': 'EventSearch', 'props': props}):
                       {'data': data, 'paginator': {'total': total}}}}}}
            return '<script id="__NEXT_DATA__">' + json.dumps(payload) + '</script>'

        items, report = tab_scan(source, settings, get, {})
        self.assertEqual(len(items), 3)
        self.assertTrue(report['complete'])
        self.assertEqual(report['pages'], 3)
        self.assertEqual(sum(row['prefecture'] == '01' for row in items), 2)
        self.assertTrue(all(row['types'] == ['installation'] for row in items))

    def test_venue_markup_uses_explicit_date_attributes_and_no_movie_links(self):
        calendar = next(c for c in config()['official_calendars'] if c['id'] == 'tokyo-photo-museum')
        html = """<table class="scheduleTable"><tr><td class="ex"><a class="detail_ref" href="/exhibition/5/">本展</a>
        <p class="date"><span data-date="2026-12-01"></span>～<span data-date="2027-01-17"></span></p></td>
        <td class="ex"><a class="detail_ref" href="/movie/7/">映画</a></td></tr></table>"""
        items, unread, excluded = parse_official(html, calendar)
        self.assertEqual((len(items), unread, excluded), (1, 0, 0))
        self.assertEqual((items[0]['start'], items[0]['end'], items[0]['prefecture']), ('2026-12-01', '2027-01-17', '13'))


class ExhibitionInventoryTests(unittest.TestCase):
    def setUp(self):
        self.instant = datetime(2026, 11, 25, 3, tzinfo=timezone.utc)
        self.settings = config()

    def example(self, source='internet-museum', ending='2026-12-12', *, url=None, start='2026-11-01', venue='国立新美術館', official=False, prefecture='13'):
        return observation(source, url=url or f'https://www.example.org/{source}', title='特別展「植物と記憶」',
                           venue=venue, prefecture=prefecture, dates=(start, ending), official=official)

    def test_venue_follow_uses_canonical_alias_and_confirmed_location(self):
        aliases = self.settings['venue_aliases']
        venue = {'venue': '国立新美術館', 'country': 'JP', 'prefecture': '13'}
        ref = venue_reference(venue, aliases)
        romanized = {**venue, 'venue': 'The National Art Center, Tokyo'}
        self.assertEqual(venue_reference(romanized, aliases), ref)
        self.assertNotEqual(venue_reference({**venue, 'prefecture': '26'}, aliases)['venue_id'], ref['venue_id'])
        self.assertEqual(venue_reference({**venue, 'venue': '会場未定'}, aliases), {})

    def test_offseason_venue_directory_keeps_aliases_and_excludes_unlocated_strings(self):
        rows = {s: {'country': 'JP', 'prefecture': '13', 'venue': s}
                for s in ('東京都', '会場未定', 'GALLERY TEST 119')}
        venues = venue_directory(rows)
        by_name = {v['name']: v for v in venues}
        self.assertNotIn('東京都', by_name)
        self.assertNotIn('会場未定', by_name)
        self.assertEqual(by_name['GALLERY TEST 119']['kind'], 'gallery')
        mot = by_name['東京都現代美術館']
        self.assertIn('Museum of Contemporary Art Tokyo', mot['aliases'])
        old = venue_reference({'country':'JP','prefecture':'13','venue':mot['aliases'][0]}, self.settings['venue_aliases'])
        self.assertIn(old['venue_id'], [mot['id'], *mot.get('legacy', [])])
        self.assertEqual(len(venues), len({v['id'] for v in venues}))

    def test_official_dates_win_without_erasing_conflict_or_changing_id(self):
        prior = merge_observations([], [self.example()], self.settings, self.instant)
        authoritative = self.example('national-art-center', '2026-12-10', official=True)
        result = merge_observations(prior, [authoritative], self.settings, self.instant)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['id'], prior[0]['id'])
        self.assertEqual(result[0]['end_date'], '2026-12-10')
        self.assertTrue(result[0]['official'])
        self.assertTrue(result[0]['date_conflict'])
        self.assertEqual(len(result[0]['evidence']), 2)

    def test_same_title_other_venue_or_year_is_not_merged(self):
        records = [self.example(), self.example('artexhibition', start='2027-11-01', ending='2027-12-12'),
                   self.example('tokyo-art-beat', venue='大阪の画廊', prefecture='27')]
        self.assertEqual(len(merge_observations([], records, self.settings, self.instant)), 3)

    def test_seasonal_title_variants_share_a_recommendation_without_replacing_reading_ids(self):
        source = self.example()
        title = '青年武良茂（水木しげる）と戦争'
        rows = [
            {**source, 'id': 'variant', 'title_original': f'秋の企画展「{title}」', 'start_date': source['start'],
             'end_date': source['end'], 'country': 'JP', 'flags': ['special'], 'evidence': [{**source, 'title': f'秋の企画展「{title}」'}]},
            {**source, 'id': 'original', 'title_original': f'「{title}」', 'start_date': source['start'],
             'end_date': source['end'], 'country': 'JP', 'evidence': [{**source, 'title': title, 'url': 'https://other.example/show'}]},
        ]
        items = public_items({'items': rows})
        self.assertEqual(set(items), {'variant', 'original'})
        self.assertEqual(items['variant']['duplicate_group'], items['original']['duplicate_group'])
        self.assertEqual(items['variant']['recommendation'], items['original']['recommendation'])
        self.assertTrue(items['variant']['recommendation']['provisional'])
        self.assertLess(items['variant']['recommendation']['tier'], 3)
        self.assertEqual([source['url'] for source in items['variant']['related_sources']], ['https://other.example/show'])

    def test_festival_label_and_syndication_do_not_establish_importance(self):
        title = '北湾国際芸術祭 2027'
        source = {'title': title, 'url': 'https://www.directory.example/1', 'official': False}
        row = {'id': 'festival', 'title_original': title, 'evidence': [source]}
        add_recommendations({'festival': row})
        self.assertEqual(row['recommendation']['importance_score'], 0)
        row['evidence'] += [{**source, 'url': 'https://directory.example/2'},
                            {**source, 'title': '芸術祭', 'url': 'https://other.example/1'}]
        add_recommendations({'festival': row})
        self.assertEqual(row['recommendation']['importance_score'], 0)
        row['evidence'].append({**source, 'url': 'https://another.example/1'})
        add_recommendations({'festival': row})
        self.assertEqual(row['recommendation']['importance_score'], 0)

    def test_verified_programme_applies_to_its_reviewed_dates(self):
        row = {'id': 'survey', 'title_original': '展覧会', 'start_date': '2026-11-01', 'end_date': '2026-11-30'}
        review = {'ids': ['survey'], 'start_date': row['start_date'], 'end_date': row['end_date'],
                  'facts': [{'points': 24, 'reason': '本届节目资料。', 'quote': '本展の作品',
                             'url': 'https://museum.example/programme'}]}
        policy = {'programme_facts': [review], 'overrides': [{'ids':['survey'], 'delta':10, 'reason':'变更已核对'}]}
        add_recommendations({'survey': row}, policy)
        self.assertEqual(row['recommendation']['importance_score'], 34)
        self.assertTrue(row['recommendation']['dates_verified'])
        row['end_date'] = '2027-01-20'
        add_recommendations({'survey': row}, policy)
        self.assertEqual(row['recommendation']['importance_score'], 10)
        self.assertFalse(row['recommendation']['dates_verified'])
        with self.assertRaisesRegex(ValueError,'invalid_exhibition_score_override'):
            add_recommendations({'survey':row},{'overrides':[{'ids':['survey'],'delta':21,'reason':'超出限制'}]})

    def test_reports_require_title_and_venue_or_evidence_and_count_independent_publishers(self):
        row = {'id':'show','title_original':'企画展 光をつなぐこと','venue':'東京試験美術館',
               'start_date':'2026-11-01','end_date':'2026-12-31'}
        def news(url, source, **changes):
            return {'canonical_url':url,'source_id':source,'channel':'art','language':'ja','published_at':'2026-11-12',
                    'title_original':'光をつなぐこと 東京試験美術館 開幕', **changes}
        sources = [{'id':'foreign','publisher_country':'US'},{'id':'official','source_type':'official'}]
        reports = [news('https://artexhibition.jp/topics/news/editorial','artexhibition'),
                   news('https://artexhibition.jp/topics/news/another','artexhibition'),
                   news('https://www.tokyoartbeat.com/articles/review','tokyo-art-beat'),
                   news('https://example.com/editorial','independent'),
                   news('https://international.example/editorial','foreign')]
        ignored = [
            news('https://artexhibition.jp/exhibitions/listing','artexhibition'),
            news('https://www.tokyoartbeat.com/events/-/in-catalogue','tokyo-art-beat'),
            news('https://www.museum.or.jp/event/95','museum'), news('https://museum.example/press','official'),
            news('https://copy.example/entry','copy',article_author='PR TIMES'),
            {**news('https://wrong.example/entry','wrong'),'title_original':'光をつなぐこと 京都試験美術館 開幕'},
        ]
        for n, expected in enumerate((0,5,5,9,12,15)):
            result, matching = ReportIndex(ignored + reports[:n],sources).match([row],None,[])
            self.assertEqual(result,expected)
            self.assertEqual(len({entry['editor'] for entry in matching}),min(4,max(0,n-1 if n>=2 else n)))
        direct = [{**news('https://direct.example/article?id=12','direct'),'title_original':'展覧会の記事'}]
        index=ReportIndex(direct)
        self.assertEqual(index.match([row],None,[{'url':'https://direct.example/article?id=12&utm_source=rss'}])[0],5)
        self.assertEqual(index.match([row],None,[{'url':'https://direct.example/article?id=34'}])[0],0)
        add_recommendations({'show':row}, {}, news=reports[:3])
        self.assertEqual(row['recommendation']['reports'],[reports[0]['canonical_url'],reports[2]['canonical_url']])

    def test_wikidata_thresholds_group_cap_and_unknown(self):
        names = ['芳川敦史','川谷江里','大友春成','鈴村春美','内海葉奈']
        artists = [{'qid':f'Q{i+1}','name':name,'sitelinks':n} for i,(name,n) in enumerate(zip(names,[39,15,5,40,0]))]
        index = ArtistIndex(artists)
        for name,n in zip(names,[14,14,8,20,3]):
            self.assertEqual(index.score([{'title_original':name+'展'}],[])[0],n)
        points, people, status = index.score([{'title_original':'三人展 ' + '・'.join(names[:4])}],[])
        self.assertEqual(points,11.2)
        self.assertEqual([person['name'] for person in people],names[:3])
        self.assertEqual(status,'matched')
        self.assertEqual(index.score([{'title_original':'未記載の展'}],[]),(0,[],'unknown'))
        self.assertEqual(index.score([{'title_original':'テーマ展'}],['出品作家：鈴村春美'])[0],20)
        self.assertEqual(index.score([{'title_original':'芳川敦史展'}],['芳川は鈴村春美賞を受賞しました。'])[0],14)
        self.assertEqual(index.score([{'title_original':'原画展'}],['本展は芳川敦史の作品を展示します。'])[0],14)

    def test_compilations_only_count_named_headline_and_exclude_promotions_even_by_evidence(self):
        exhibit = {'title_original':'ニコライ・アストルップ 創造する庭','title_zh':'阿斯特鲁普 创作的庭院',
                   'title_en':'Nikolai Astrup The Garden of Growth', 'venue':'東京ステーションギャラリー'}
        venue = {'name':exhibit['venue'],'aliases':['Tokyo Station Gallery']}
        name = exhibit['title_original']
        exclusions = (
            ('https://artexhibition.jp/topics/news/1', f'{name} 招待券プレゼント'),
            ('https://www.tokyoartbeat.com/articles/tickets', f'【有料会員限定】{name}のチケットを５組'),
            ('https://www.art-it.asia/top/1/', f'{name} チケットプレゼント'),
            ('https://www.art-it.asia/top/2/', f'{name} @ 東京ステーションギャラリー'),
            ('https://artexhibition.jp/exhibitions/3', name),
            ('https://www.tokyoartbeat.com/events/-/garden', name),
            ('https://www.museum.or.jp/event/4', name),
            ('https://www.art-it.asia/top/admin_ed_pics/5/', name),
        )
        def article(url, title, **metadata):
            return {'canonical_url':url,'title_original':title,'language':'ja',
                    'excerpt_original':name + ' 東京ステーションギャラリー',**metadata}
        articles = [article(url,title) for url,title in exclusions]
        roundup = article('https://artexhibition.jp/topics/news/roundup', '【2026年11月】注目の美術展20')
        self.assertEqual(ReportIndex(articles + [roundup]).match([exhibit],venue,
            [{'url':x['canonical_url']} for x in articles + [roundup]])[0], 0)
        named = article('https://artexhibition.jp/topics/news/27',
                        f'27、28日に開幕した美術展「{name}」（東京ステーションギャラリー）')
        zh = article('https://report.example/story', '開幕ニュース', editorial_title_zh=exhibit['title_zh'])
        en = {**article('https://reviews.example/review',exhibit['title_en']),
              'excerpt_original':'Opening this autumn at the Tokyo Station Gallery','language':'en'}
        points, rows = ReportIndex([roundup, named, zh, en]).match([exhibit],venue,[])
        self.assertEqual(points,15)
        self.assertEqual({r['url'] for r in rows},{x['canonical_url'] for x in (named,zh,en)})

    def test_artists_extract_full_names_before_cache_lookup_and_keep_absence_distinct(self):
        people = [
            {'qid':'Q3811956','name':'KEI','aliases':['Kei'],'sitelinks':41},
            {'name':'kei kanda','lookup_status':'no_wikidata'},
            {'qid':'Q4','name':'藤原千也','sitelinks':44},
            {'qid':'Q5','name':'野地美樹子','sitelinks':15},
        ]
        index = ArtistIndex(people)
        for title in ('生誕100年 藤原千也','没後20年 藤原千也展','歿後5年 藤原千也 回顧展',
                      '藤原千也 展','藤原千也「新作」','藤原千也：静かな朝','FOREVER 藤原千也氏を偲んで'):
            with self.subTest(title=title):
                self.assertEqual(index.score([{'title_original':title}],[]),(20,[people[2]],'matched'))
        for title in ('藤原千也 と 野地美樹子','藤原千也×野地美樹子','藤原千也・野地美樹子'):
            self.assertEqual(index.score([{'title_original':title}],[]),(20,[people[2]],'matched'))
        self.assertEqual(index.score([{'title_original':'kei kanda「KALMANKALPEA」'}],[]),
                         (3,[people[1]],'no_wikidata'))
        self.assertEqual(index.score([{'title_original':'KEI：新しい作品'}],[]),(20,[people[0]],'matched'))
        self.assertEqual(index.score([{'title_original':'田中理恵展'}],[])[2],'lookup_pending')
        self.assertEqual(index.score([{'title_original':'テーマ展'}],[]),(0,[],'unknown'))
        self.assertEqual(index.score([{'title_original':'テーマ展'}],
                                     ['本展について。出品作家：藤原千也、野地美樹子'])[0],16)

    def test_rotating_collections_and_recurring_activities_stay_regular(self):
        cases = ('毎月３のつく日はミレーの日','冬の横山大観コレクション選','東山魁夷館コレクション2026 第Ⅲ期',
                 'コレクションing','特集 渡来人が見た長野','特集展示 刀の装い','所蔵品展 風景',
                 '館蔵品展 洋画','収蔵品展 風景','館内展示 Ⅲ期','常設展 秋の風景')
        for title in cases:
            with self.subTest(title=title):
                self.assertTrue(collection({'title_original':title,'venue':'東京国立博物館'}))
        for title,venue in (
            ('ゴールドマン コレクション展','試験美術館'),
            ('テート美術館 所蔵品展','試験美術館'),
            ('山種コレクション 開館60周年記念特別展','山種美術館'),
            ('企画展 館蔵品展の試み','試験美術館'),
        ):
            self.assertFalse(collection({'title_original':title,'venue':venue}))
        for title in ('第3回 講演会「館蔵品について」','関連ワークショップ：紙を折る',
                      'ZEN NIGHT TOKYO','特別夜間開館 近代美術'):
            self.assertIsNotNone(related_event({},[{'title':title}]))

    def test_registered_venue_merges_aliases_and_keeps_unconfirmed_strings_out(self):
        register = VenueRegister(load_entries(VENUES,'venues'))
        canonical = [
            ('25','MIHO MUSEUM','ミホミュージアム','A'),
            ('14','横須賀美術館','【9月5日再オープン】横須賀美術館','A'),
            ('13','静嘉堂文庫美術館','静嘉堂＠丸の内','A'),
            ('13','武蔵野美術大学美術館','武蔵野美術大学 美術館・図書館','B'),
            ('13','東京藝術大学大学美術館','東京藝術大学 大学美術館・陳列館','S'),
            ('13','美術愛住館','堺屋太一記念 東京藝術大学 美術愛住館','C'),
            ('13','長谷川町子美術館','長谷川町子美術館・長谷川町子記念館','B'),
            ('35','山口情報芸術センター','YCAM','B'),
            ('24','三重県総合博物館','三重県総合博物館（MieMu）','B'),
            ('19','中村キース・ヘリング美術館','Nakamura Keith Haring Collection','B'),
            ('13','PARCO MUSEUM TOKYO','PARCO MUSEUM','C'),
            ('13','東京シティビュー','六本木ヒルズ 東京シティビュー','D'),
            ('41','佐賀県立博物館・美術館','佐賀県立博物館・佐賀県立美術館','B'),
            ('40','北九州市立美術館','北九州市立美術館本館','B'),
            ('14','そごう美術館','そごう美術館（横浜駅東口 そごう横浜店 6階）','B'),
        ]
        for pref,name,variant,tier in canonical:
            with self.subTest(venue=name):
                a = register.match({'venue':name,'prefecture':pref})
                b = register.match({'venue':variant,'prefecture':pref})
                self.assertEqual(a['id'],b['id'])
                self.assertEqual(a['tier'],tier)
        for pref,name,tier in (
            ('13','皇居三の丸尚蔵館','S'), ('13','国立映画アーカイブ','S'), ('20','北斎館','A'),
            ('13','東京ステーションギャラリー','A'), ('13','三菱一号館美術館','A'),
            ('14','神奈川県立近代美術館 葉山','A'), ('28','横尾忠則現代美術館','A'),
            ('13','SOMPO美術館','A'), ('12','DIC川村記念美術館','A'),
        ):
            match = register.match({'venue':name,'prefecture':pref})
            self.assertEqual((match['tier'],match['kind']),(tier,'museum'))
        for pref,name in (('13','東京都'),('27','大阪府'),('14','神奈川県'),('13','未確認の一時会場')):
            self.assertIsNone(register.match({'venue':name,'prefecture':pref}))

    def test_non_person_titles_cannot_earn_a_no_wikidata_score(self):
        false_names = (
            'デュエット','共時的星叢','異国へのあこがれ','禅とジブリ','唐物誕生','酒にのまれ',
            'マリメッコ','トーベ','ムーミン','洋家具','浮世絵','版元たち','職人たち','師たち','そして国芳',
            '根っこ','書のこれから','神々のすがた','観潮楼歌会','堺緞通','茶碗百点','ビナダム',
            'Information','BEYOND EARTH','ロビー','アーツ・アンド・クラフツ','画家とモデル',
            'ジャム・セッション','揺らぐかたち','ジャポニスム','足利樺崎寺','BONBO STARS','盛岡藩領物産','金曜ロードショー','宇宙人神合懇','日本民藝館','HAMADARAKA','バルビゾン派','Barbizon','nezu','inoli','たのしいの世界','夏の展覧','港の誕生','鳥のコレクション',
        )
        index = ArtistIndex([{'name':name,'lookup_status':'no_wikidata'} for name in false_names] +
                            [{'name':'棟方志功','qid':'Q693484','sitelinks':14}])
        for name in false_names:
            with self.subTest(name=name):
                self.assertEqual(index.score([{'title_original':name+'「展示」'}],[])[0],0)
        self.assertEqual(index.score([{'title_original':'である棟方志功「新作」'}],[])[1][0]['name'],'棟方志功')
        self.assertEqual(index.score([{'title_original':'トーベとムーミン展'}],[])[0],0)
        self.assertEqual(index.score([{'title_original':'デュエット と 棟方志功'}],[])[1][0]['name'],'棟方志功')

    def test_exact_artist_identity_can_use_normalized_kanji_and_spaces(self):
        artists = [{'name':'高麦鴎崎','qid':'Q17','sitelinks':14},
                   {'name':'金子鴎亭','qid':'Q18','sitelinks':15}]
        index = ArtistIndex(artists)
        self.assertEqual(index.score([{'title_original':'髙麥 鷗﨑展'}],[])[1][0]['qid'],'Q17')
        self.assertEqual(index.score([{'title_original':'金子鷗亭 と 書のこれから'}],[])[1][0]['qid'],'Q18')

    def test_recover_named_artists_from_catalogue_headings_and_credits(self):
        expected = {
            'e5e84f9d91fa44b37c04':'竹久夢二','221e82cc71cd7495c423':'円山応挙',
            '4a5666dd369954fe83b9':'駒井哲郎','5e5f91b28f4126de7ca5':'中西夏之',
            'ef3c2f4f07db5ef837fb':'横尾忠則','39cd9919f99c54fda709':'岸田劉生',
            'a943de76552e66feb1f0':'溝口健二','f09ddb99a71751cb63a7':'ユアサエボシ',
            '8193c0e363aab16d8863':'ヨシタケシンスケ','fb82705bb6689062753d':'きくちちき',
            '363ec9d24960618b904e':'金子鷗亭','129bbfa3ca797294964c':'水野勝規',
        }
        catalogue = read_catalog()
        rows = public_items({**catalogue,'items':[row for row in catalogue['items']
                            if row['id'].removeprefix('jp-ex-') in expected]},details=read_details())
        for id, name in expected.items():
            with self.subTest(name=name):
                rec = rows['jp-ex-'+id]['recommendation']
                self.assertIn(name,rec['artists'])
                self.assertGreater(rec['importance_assessment'][2]['points'],0)

    def test_catalogue_venues_receive_tiers_and_known_aliases_share_a_place(self):
        entries = [{'id':'checked','name':'確認美術館','aliases':[],'prefecture':'13','kind':'museum','tier':'A'}]
        catalogue = [
            {'venue':name,'country':'JP','prefecture':'13'}
            for name in ('東京','東京都','','未定','確認美術館','新ギャラリイ','試験博物館','Space Green')
        ]
        register = VenueRegister(entries,catalogue)
        for row in catalogue[:4]:
            self.assertIsNone(register.match(row))
        self.assertEqual([register.match(row)['tier'] for row in catalogue[4:]],['A','C','B','D'])
        register = VenueRegister(load_entries(VENUES,'venues'))
        for pref, name, alias in (
            ('20','八ヶ岳美術館','八ヶ岳美術館 原村歴史民俗資料館'),
            ('25','滋賀県立陶芸の森','滋賀県立陶芸の森 陶芸館'),
            ('23','名古屋刀剣博物館','名古屋刀剣博物館「名古屋刀剣ワールド」'),
            ('19','中村キース・ヘリング美術館','中村キース・へリング美術館'),
            ('13','タカ・イシイギャラリー京橋','タカ・イシイギャラリー'),
            ('13','トーキョーアーツアンドスペース本郷','トーキョーアーツアンドスペース本郷（TOKAS本郷）'),
            ('13','UNPEL GALLERY','UNPEL GALLERY（アンペルギャラリー）'),
        ):
            with self.subTest(venue=name):
                self.assertEqual(register.match({'prefecture':pref,'venue':name})['id'],
                                 register.match({'prefecture':pref,'venue':alias})['id'])

    def test_collections_and_containment_on_the_production_catalogue(self):
        duplicate_sets = (
            ('221e82cc71cd7495c423','3c9fd9b1091bfba934e7','f67e77d65dd1fc2dffe0'),
            ('0d809c96ad4002eb5d15','7973bf72b7e0c68879f6'),
            ('6d9c0d54365488a5cd83','8b546f9d7ef989d3b012'),
        )
        ordinary = ('7ea55aee10ac766567a8','4b8e9727d4661069321b')
        keys = {key for case in duplicate_sets for key in case} | set(ordinary)
        catalogue = read_catalog()
        rows = public_items({**catalogue,'items':[row for row in catalogue['items']
                            if row['id'].removeprefix('jp-ex-') in keys]},details=read_details())
        for case in duplicate_sets:
            self.assertEqual(len({rows['jp-ex-'+id]['duplicate_group'] for id in case}),1)
        for id in ordinary:
            rec = rows['jp-ex-'+id]['recommendation']
            self.assertEqual(rec['group'],'regular')
            self.assertEqual(rec['importance_assessment'][1]['points'],0)

    def test_provisional_is_half_the_confirmed_same_tier_median_and_collections_score_zero(self):
        venue = {'id':'tokyo','name':'東京試験美術館','aliases':['東京試験館'],'prefecture':'13','kind':'museum','tier':'S'}
        dates = {'start_date':'2026-11-01','end_date':'2026-12-31'}
        rows = {key:{'id':key,'venue':'東京試験館','prefecture':'13','title_original':title,**dates}
                for key,title in [('one','光の回顧展'),('two','星の回顧展'),('new','鈴村春美展'),
                                  ('collection','MOMATコレクション'),('display','[2026秋期] コレクションルーム 特集'),
                                  ('night','ZEN NIGHT TOKYO'),('workshop','ワークショップ「造形」'),
                                  ('talk','ギャラリートーク：展示のお話')]}
        policy = {'programme_facts': [
            {'ids':[key],**dates,'facts':[{'points':p,'quote':'本展の作品','reason':'館方の資料','url':'https://official.example/'}]}
            for key,p in [('one',12),('two',24),('collection',30)]
        ]}
        press = [{'source_id':str(n),'title_original':'鈴村春美展 東京試験館','canonical_url':f'https://{n}.example/review',
                  'language':'ja','channel':'art','published_at':'2026-11-10'} for n in range(3)]
        add_recommendations(rows,policy,venues=[venue],artists=[{'qid':'Q4','name':'鈴村春美','sitelinks':40}],news=press)
        self.assertEqual([i['points'] for i in rows['new']['recommendation']['importance_assessment']], [25,9,20,12])
        self.assertTrue(rows['new']['recommendation']['provisional'])
        self.assertEqual(rows['new']['recommendation']['importance_score'],66)
        for key in ('collection','display'):
            self.assertEqual(rows[key]['recommendation']['group'],'regular')
            self.assertEqual(rows[key]['recommendation']['importance_assessment'][1]['points'],0)
        for key in ('night','workshop','talk'):
            self.assertIsNone(rows[key]['recommendation'])
            self.assertTrue(rows[key]['related_event'])

    def test_venue_alias_matches_the_correct_prefecture_and_missing_venue_is_unknown(self):
        rows=[{'id':id,'name':'同名美術館','aliases':['Example Museum'],'prefecture':pref,'tier':tier}
              for id,pref,tier in [('north','01','A'),('east','13','S')]]
        register=VenueRegister(rows)
        self.assertEqual(register.match({'venue':'Example Museum','prefecture':'13'})['tier'],'S')
        self.assertEqual(register.match({'venue':'Example Museum','prefecture':'01'})['id'],'north')
        self.assertIsNone(register.match({'venue':'Example Museum'}))
        self.assertIsNone(register.match({'venue':'Example Museum','prefecture':'26'}))
        self.assertIsNone(register.match({'venue':'Example Museum','country':'US','prefecture':'13'}))

    def test_same_venue_dates_and_contained_titles_merge_but_other_dates_do_not(self):
        dates={'start_date':'2026-11-11','end_date':'2026-12-11','venue_id':'same'}
        items={
            'kyushu-long': {'id':'kyushu-long',**dates,'title_original':'特集展示 きゅーはくの琉球コレクション'},
            'kyushu-short': {'id':'kyushu-short',**dates,'title_original':'「きゅーはくの琉球コレクション」'},
            'tokyo-long': {'id':'tokyo-long',**dates,'title_original':'東京都美術館開館100周年記念 あなたが世界を読むために'},
            'tokyo-short': {'id':'tokyo-short',**dates,'title_original':'あなたが世界を読むために'},
            'unrelated': {'id':'unrelated',**dates,'title_original':'あなたが世界を読むために','venue_id':'other'},
            'next-edition': {'id':'next-edition',**dates,'title_original':'あなたが世界を読むために','end_date':'2026-12-12'},
        }
        add_recommendations(items)
        self.assertEqual(len({row.get('duplicate_group',key) for key,row in items.items()}),4)
        self.assertEqual(items['kyushu-long']['duplicate_group'],items['kyushu-short']['duplicate_group'])
        self.assertEqual(items['tokyo-long']['duplicate_group'],items['tokyo-short']['duplicate_group'])
        self.assertNotIn('duplicate_group',items['next-edition'])

    def test_catalogue_title_variants_merge_to_one_ranking_row(self):
        # The catalogue must retain its original ids and links after scoring.
        cases = (
            ('91352820b58559de6a9b','9416a2ea2d55d34e0e68'),  # 井田照一 / 井田昭一
            ('d74c49b5b8046fa141de','dd62f972d056a9bd3d01'),  # 躍動する明代の書
            ('0b5fdaddefafe8c0ef80','9ac2cf424c2df568f49c'),  # 石原豪人
            ('67cacff20093a1766cd9','90a5791bac29b13bf852'),  # 山内光枝
            ('01a1d152cd82ff6f30bc','b2bf43dd8ce19d954844'),  # 遅延幾何学 II / 2
            ('2658067097fd7c73037c','29da78d3d4c11a3db975'),  # パリ展 1976ｰ77
            ('89897d562564d86d2fd2','a00e96229ad8de65364c','fabffa951f3ff7ec56ea'),  # 鴨居 玲
            ('572d8d9c2a5f5d1e6f8f','efceb452842ceeb6a2bc'),  # 虎徹と助広
            ('4a974c08f19001f21710','4f28345f761df512d010'),  # 小杉放菴
            ('6172352dddd08e54c07c','c7a523b9652d757319b8'),  # 干支巡礼
            ('e298e50736582006bf44','f019c4c1da2744ff3dd4'),  # 占いと呪い
            ('dc164c71e6c609c9da84','efd34ee0076ec47a90ad'),  # 笠井誠一
            ('72207a54218a8b66c5ea','7e8c59ff0c8431f98dea'),  # 松延総司
            ('85035a258e8a543021e6','be63d10b5a1d3a109871'),  # 岸田劉生
            ('31ec4b287046d7b5908c','d584754891adec5a8fdb'),  # 光と香り
            ('49c462659d2145bf50d9','fd6e3810e5c2f03eaa63'),  # 松本文仁
            ('17be92a9236c79c51ad3','27e4146d072045775d85'),  # 沙流川に生きる
            ('0d458bb809407333b232','9d5188306fbcefb3259a','e0d7fd59169f228f1156'),  # KIRIKANE
            ('1bb28319dbea60747863','d92a324490831e6cf996'),  # 山種コレクション I / 1
        )
        catalogue = read_catalog()
        ids = {'jp-ex-' + key for case in cases for key in case}
        rows = public_items({**catalogue, 'items':[r for r in catalogue['items'] if r['id'] in ids]})
        self.assertEqual(set(rows),ids)
        representatives = set()
        for case in cases:
            group = [rows['jp-ex-' + key] for key in case]
            with self.subTest(title=group[0]['title_original']):
                keys = {row.get('duplicate_group',row['id']) for row in group}
                self.assertEqual(len(keys),1)
                representatives.update(keys)
                self.assertTrue(all(row['evidence'] for row in group))
        self.assertEqual(len(representatives),len(cases))

    def test_companion_title_and_numbered_editions_remain_separate(self):
        dates = {'start_date':'2026-11-11','end_date':'2026-12-11','venue_id':'test'}
        titles = ('「はじめての風景」展 / 同時開催：「別の庭の風景」', '「別の庭の風景」',
                  '二十世紀近代美術シリーズ 1', '二十世紀近代美術シリーズ 2',
                  '清永安雄 「記憶のかけら」', '長嶋五郎 「記憶のかけら」')
        rows = {str(i):{'id':str(i),'title_original':title,**dates} for i,title in enumerate(titles)}
        add_recommendations(rows)
        self.assertEqual(len({r.get('duplicate_group',r['id']) for r in rows.values()}),len(titles))

    def test_confirmed_anniversary_title_adds_no_importance_points(self):
        title = '美術館開館100周年記念 夢の風景'
        source = {'title': title, 'url': 'https://directory.example/exhibition', 'official': False}
        row = {'id': 'anniversary', 'title_original': title, 'evidence': [source]}
        add_recommendations({'anniversary': row})
        self.assertEqual(row['recommendation']['tier'], 1)
        row['evidence'].append({**source, 'url': 'https://museum.example/exhibition', 'official': True})
        add_recommendations({'anniversary': row})
        self.assertEqual(row['recommendation']['tier'], 1)
        self.assertEqual(row['recommendation']['importance_score'], 0)

    def test_current_official_introduction_confirms_only_the_curatorial_scope(self):
        url = 'https://museum.example/exhibitions/okada'
        source = {'url': url, 'source': 'test-museum', 'title': '幻の馬', 'official': True}
        row = {'id': 'photo-show', 'title_original': source['title'], 'evidence': [source]}
        intro = {'url': url, 'source': source['source'], 'status': 'introduction',
                 'paragraphs': ['集大成となる本展は、東京の美術館で開催する初の大規模展です。']}
        public = public_items({'items': [row]}, details={'entries': {row['id']: intro}})
        recommendation = public[row['id']]['recommendation']
        self.assertEqual((recommendation['tier'], recommendation['importance_score']), (1, 8))
        self.assertEqual([item['points'] for item in recommendation['importance_assessment']], [0, 8, 0, 0])
        self.assertEqual(recommendation['url'], url)
        self.assertFalse(recommendation['provisional'])

    def test_intro_promotion_requires_current_first_party_programme_evidence(self):
        url = 'https://museum.example/exhibitions/subject'
        source = {'url': url, 'source': 'test-museum', 'title': '作品と資料', 'official': True}
        row = {'id': 'survey', 'title_original': source['title']}
        major = {'url': url, 'source': source['source'], 'status': 'introduction',
                 'paragraphs': ['本展は、待望の大回顧展です。']}
        cases = {
            'current retrospective': (source, major, 6),
            'large show after a long gap': (source, {**major, 'paragraphs': ['本展は、日本では24年ぶりの大規模個展となり、作品を紹介します。']}, 8),
            'previous show': (source, {**major, 'paragraphs': ['本展は、2018年の大回顧展で出版された資料を展示します。']}, 0),
            'first at this venue': (source, {**major, 'paragraphs': ['本展は、当ギャラリーで初の個展です。']}, 0),
            'association with a festival': (source, {**major, 'paragraphs': ['恵比寿映像祭は、国内最大規模の国際フェスティヴァルです。']}, 0),
            'shared page': ({**source, 'shared_index_url': True}, major, 0),
            'changed source': (source, {**major, 'url': url + '/other'}, 0),
            'third-party report': ({**source, 'official': False}, {**major, 'official_url': url}, 6),
            'excerpt': (source, {**major, 'status': 'excerpt'}, 0),
        }
        for label, (evidence, intro, programme_points) in cases.items():
            with self.subTest(label=label):
                candidate = {**row, 'evidence': [evidence]}
                add_recommendations({row['id']: candidate}, introductions={row['id']: intro})
                self.assertEqual(candidate['recommendation']['importance_assessment'][1]['points'], programme_points)

    def test_standalone_one_day_talk_and_a_one_day_exhibition_are_distinct(self):
        dates = {'start_date': '2026-11-27', 'end_date': '2026-11-27'}
        items = {'lecture': {'id': 'lecture', 'title_original': '連続講座「収集史」', **dates},
                 'show': {'id': 'show', 'title_original': '作品展「一日の絵」', **dates}}
        add_recommendations(items)
        self.assertEqual(items['lecture']['related_event'], '讲座')
        self.assertNotIn('related_event', items['show'])

    def test_missing_source_on_next_run_preserves_the_archived_exhibition(self):
        prior = merge_observations([], [self.example()], self.settings, self.instant)
        result = merge_observations(prior, [], self.settings, self.instant)
        self.assertEqual(result, prior)

    def test_compact_catalogue_keeps_details_on_their_own_page_with_matching_provenance(self):
        source = {**self.example(), 'intro_excerpt': '公開の短い紹介'}
        row, = merge_observations([], [source], self.settings, self.instant)
        catalogue = {'generated_at': None, 'items': [row], 'coverage': {'sources': {'internet-museum': {'name': 'Internet Museum'}}}}
        items = public_items(catalogue)
        detail = {row['id']: {'status': 'introduction', 'url': source['url'], 'source': source['source'], 'paragraphs': ['説明です。']}}
        index, = compact_list(catalogue, items)['items']
        self.assertEqual(index['id'], row['id'])
        self.assertEqual(index['venue_id'], items[row['id']]['venue_id'])
        self.assertNotIn('evidence', index)
        payload = detail_view(row, {'entries': detail}, catalogue['coverage'])
        self.assertEqual(payload['description']['paragraphs'], ['説明です。'])
        self.assertEqual(payload['sources'], {'internet-museum': 'Internet Museum'})
        detail[row['id']]['url'] = 'https://example.org/stale'
        self.assertEqual(pick_intro(row, detail)['status'], 'excerpt')

    def test_an_official_collection_hub_can_reuse_its_url_without_reassigning_notes(self):
        page = 'https://www.example.org/collection/?type=now'
        earlier = {**self.example(url=page), 'shared_index_url': True}
        later = {**self.example(url=page, start='2027-11-01', ending='2027-12-12'), 'shared_index_url': True}
        old = merge_observations([], [earlier], self.settings, self.instant)
        result = merge_observations(old, [later], self.settings, self.instant)
        self.assertEqual(len(result), 2)
        self.assertEqual(next(r for r in result if r['start_date'] == '2026-11-01')['id'], old[0]['id'])


class ProgrammeAttributionTests(unittest.TestCase):
    def facts(self, *paragraphs, venue=None):
        from backend.exhibition_programme import programme_evidence
        return {f['kind']: f for f in programme_evidence(
            [{'url': 'https://museum.example/show', 'paragraphs': list(paragraphs)}], [venue])}

    def test_named_roundup_is_one_vote_but_never_an_exhibit_inventory(self):
        for title, headline, venue, wrong, right in (
            ('アンドリュー・ワイエス展', 'いま、関西で見たい展覧会5選：アンドリュー・ワイエス展、源氏物語',
             'あべのハルカス美術館', '本展では、源氏物語にまつわる写本など約250点を紹介する。',
             '日本初公開作品15点を含む100点の作品が国内外から集結する。'),
            ('ミュシャ展 アール・ヌーヴォーの女神たち', '27、28日に開幕した美術展「ミュシャ展 アール・ヌーヴォーの女神たち」',
             '下関市立美術館', '本展では他館の日本初公開作品約300点を展示。', '本展では約150点の作品を展示。'),
        ):
            with self.subTest(title=title):
                row = {'id': 'art', 'title_original': title, 'venue': venue,
                       'evidence': [{'url': 'https://museum.example/show', 'source': 'museum', 'official': True}]}
                article = {'canonical_url': 'https://editor.example/roundup', 'title_original': headline,
                           'excerpt_original': venue, 'article_text': wrong}
                intro = {**row['evidence'][0], 'status': 'introduction', 'paragraphs': [right]}
                add_recommendations({'art': row}, {}, introductions={'art': intro}, news=[article])
                rec = row['recommendation']
                self.assertEqual(rec['reports'], [article['canonical_url']])
                self.assertEqual([f['quote'] for f in rec['programme_facts'] if f['kind']=='quantity'], [right])
                self.assertTrue(all(f['url']==intro['url'] for f in rec['programme_facts']))

    def test_series_uses_multiple_articles_but_one_vote_and_no_promotion(self):
        title, venue = '国際絵画の近代展', '東京試験美術館'
        def news(path, prefix, paragraph):
            return {'canonical_url': 'https://editor.example/'+path, 'title_original': prefix+title,
                    'excerpt_original': venue, 'article_text': paragraph}
        series = [news('part2', '対話', '本展では、多様な表現について考えます。'),
                  news('part1', '企画', 'この規模で紹介するのは、国内の美術館では初めて。')]
        row = {'id':'edition', 'title_original':title, 'venue':venue}
        for prefix in ['【PR】', '【割引】', '【グッズ開封】', '【美術館のグッズ】']:
            sponsored = news('promo',prefix,'本展では作品300点を展示。')
            self.assertEqual(ReportIndex([sponsored]).match([row],None,[{'url':sponsored['canonical_url']}])[0],0)
        add_recommendations({'edition':row}, {}, news=series)
        rec = row['recommendation']
        self.assertEqual(len(rec['reports']),1)
        self.assertEqual(rec['programme_facts'][0]['url'],series[1]['canonical_url'])

    def test_inventory_history_and_parts_are_not_exhibition_size(self):
        for line in ('今回、401点からなる井田の最重要作《Tantra》を展示する。',
                     '作家の分身《Tantra》全401点を展示。',
                     '地震発生当時に展示されていた原画108点とフィギュア類が発見されました。',
                     '本展では1,000点のうち厳選した作品を展示します。',
                     '当館は約200点を所蔵しており、本展では新作を展示。',
                     '本展では原画100点を展示しません。'):
            with self.subTest(line=line):
                self.assertNotIn('quantity', self.facts(line))
        self.assertIn('35 件', self.facts('本展では1000点のうち原画35点を展示。')['quantity']['reason'])
        for count, points in [('２０',2),('50',4),('100',5),('1,100',5)]:
            self.assertEqual(self.facts(f'本展では作品約{count}点を展示。')['quantity']['points'],points)

    def test_prefer_museum_quantity_and_deduplicate_signal_by_semantics(self):
        from backend.exhibition_programme import programme_evidence
        intros = [{'url':url, 'paragraphs':[f'本展では作品{n}点を展示。', '本展では絵画と資料を6つの章で構成する。']}
                  for url,n in [('https://museum.example/',50),('https://editor.example/',200)]]
        facts = programme_evidence(intros)
        self.assertEqual([f['points'] for f in facts if f['kind']=='quantity'],[4])
        self.assertEqual(sum(f['kind']=='structure' for f in facts),1)
        intros[0]['paragraphs'][0]='本展では絵画8点を展示。'
        self.assertFalse(any(f['kind']=='quantity' for f in programme_evidence(intros)))

    def test_loan_requires_external_lender_and_not_opening_date(self):
        for text in ('本展では秋水美術館のコレクションから名刀を展示。',
                     '静岡市美術館で11月28日から原画300点が集結する展覧会。'):
            self.assertNotIn('loan',self.facts(text,venue='秋水美術館'))
        self.assertIn('loan',self.facts('本展ではルーヴル美術館のコレクションから50点を展示。',venue='国立新美術館'))

    def test_rare_work_needs_evidence_and_cannot_stack_similar_claims(self):
        self.assertNotIn('debut',self.facts('画家は初来日後、東京に滞在しました。'))
        facts=self.facts('本展では原画を初公開。','このたび初来日する《女性の肖像》は傑作です。')
        self.assertEqual(facts['debut']['points'],10)
        self.assertIn('初来日', facts['debut']['quote'])
        self.assertNotIn('debut',self.facts('本展では作品を日本初公開しません。'))
        self.assertNotIn('return',self.facts('本展は、日本では24年ぶりの大規模個展となります。'))

    def test_more_registered_aliases_collapse_kyoto_and_tessai(self):
        register = VenueRegister(load_entries(VENUES,'venues'))
        for name, alias in [('京都文化博物館','京都府京都文化博物館'),('鉄斎美術館','清荒神清澄寺 鉄斎美術館')]:
            self.assertEqual(register.match({'venue':name})['id'],register.match({'venue':alias})['id'])

    def test_automatic_evidence_order_without_reviewed_exhibition_ids(self):
        # Compare curatorial evidence on equal venues. No manual review or identifier bonus.
        examples = {
            'loan': ('海の絵画美術展', [
                '本展では、海外美術館のコレクションから「光」をテーマに絵画・彫刻・工芸・写真など約110点を紹介する。',
                '《浜辺》は23年ぶりに来日。']),
            'research': ('近代の表現美術展', [
                '本展では監督をゲストキュレーターに迎える。',
                '本展では映像と絵画を組み合わせ、地域をまたぐ多様な作品や資料約200点を6つの章で構成して紹介します。',
                'この規模で紹介するのは、国内の美術館では初めて。']),
            'trio': ('原画の表現三人展', [
                '本展は国立の美術館で開催される初の大規模な原画展です。',
                '本展では、作品や史料をもとに表現の歴史と現代がどのようにつながるのかを紹介します。',
                '出品作家：鈴村春美、芳川敦史、安田正史']),
        }
        rows, intros, news = {}, {}, []
        for key, (title, paragraphs) in examples.items():
            url = 'https://museum.example/'+key
            rows[key] = {'id':key, 'venue':'東京試験美術館', 'title_original':title,
                         'evidence':[{'url':url,'source':'museum','official':True}]}
            intros[key] = {'url':url, 'source':'museum', 'status':'introduction', 'paragraphs':paragraphs}
            for n in range(1 if key=='trio' else 2):
                news.append({'canonical_url':f'https://editor{n}.example/{key}',
                             'title_original':title+' 東京試験美術館にて開幕'})
        add_recommendations(rows, {}, introductions=intros, news=news,
                            venues=[{'id':'v','name':'東京試験美術館','tier':'S'}],
                            artists=[{'name':'鈴村春美','qid':'Q111','sitelinks':18}])
        scores = {key:row['recommendation']['importance_score'] for key,row in rows.items()}
        self.assertGreater(scores['loan'], scores['research'])
        self.assertGreater(scores['research'], scores['trio'])
        self.assertEqual(rows['trio']['recommendation']['importance_assessment'][2]['points'], 11.2)

    def test_rarity_budget_and_exhibited_programme_points_are_auditable(self):
        from backend.exhibition_priority import capped_facts
        facts = capped_facts([{'kind':kind,'points':p} for kind,p in
                              [('debut',10),('commission',6),('access',8),('return',8),
                               ('loan',7),('scope',8),('structure',6)]])
        self.assertEqual(sum(f['points'] for f in facts),40)
        self.assertEqual(sum(f['points'] for f in facts if f['kind'] in
                             ('debut','commission','access','return')),20)

    def test_dated_foreign_credits_are_not_split_at_katakana_middle_dot(self):
        index = ArtistIndex([
            {'qid':'Q1','name':'ウィリアム','sitelinks':50},
            {'qid':'Q2','name':'ウィリアム・モリス','sitelinks':78,'life_years':[1834,1896]},
            {'qid':'Q3','name':'J.M.W. ターナー','sitelinks':87,'life_years':[1775,1851]},
        ])
        rows = [{'title_original':'ウィリアム・モリスからデザインへ'}]
        for body in ([], ['ウィリアム・モリス（1877～1963）']):
            self.assertEqual(index.score(rows, [], body)[0], 0)
        self.assertEqual(index.score(rows, [], ['ウィリアム・モリス（1834～1896）'])[1][0]['qid'], 'Q2')
        self.assertEqual(index.score([{'title_original':'ターナー展'}],
                                     ['画家J.M.W. ターナー（1775～1851）。'])[1][0]['qid'], 'Q3')

    def test_dated_bio_must_be_named_in_the_headline(self):
        index = ArtistIndex([{'name':'トーベ・ヤンソン','qid':'Q1','sitelinks':60},
                             {'name':'平井亨季','lookup_status':'no_wikidata'}])
        body = ['トーベ・ヤンソン（1914～2001）。平井亨季（1996年生まれ）。']
        self.assertEqual(index.score([{'title_original':'トーベとムーミン展'}], [], body)[0],20)
        self.assertEqual(index.score([{'title_original':'もつれる風景 平井亨季'}], [], body)[0],3)
        self.assertEqual(index.score([{'title_original':'北欧の絵本展'}], [], body)[0],0)

    def test_explicit_group_credits_over_informal_mentions(self):
        index = ArtistIndex([{'name':name,'qid':'Q'+str(i+1),'sitelinks':45}
                             for i,name in enumerate(('パブロ・ピカソ','ジュアン・ミロ','ミケル・バルセロ','谷川俊太郎'))])
        for title, text, count in [
            ('ピカソ・ミロ・バルセロの陶芸','本展はパブロ・ピカソ、ジュアン・ミロ、ミケル・バルセロの作品を中心に構成。',3),
            ('ことばと絵','本展では2人のアーティスト――パブロ・ピカソ、谷川俊太郎――による作品を紹介。',2),
        ]:
            score, people, status=index.score([{'title_original':title}],[],[text])
            self.assertEqual((score,len(people),status),(16,count,'matched'))

    def test_teams_places_and_section_names_do_not_credit_an_individual(self):
        for title in ('CAT（アート・チーム）','Galaxy','チャンネル','思考','代表作','呉越国','びっくり構図','茶道具色々'):
            index = ArtistIndex([{'name':title.split('（')[0],'qid':'Q1','sitelinks':88}])
            self.assertEqual(index.score([{'title_original':title+' 「作品」'}],[])[0],0, title)

    def test_exhibit_count_excludes_career_output_and_other_events(self):
        self.assertNotIn('quantity',self.facts('展示では約400点のデザインを手がけた画家が紹介される。'))
        self.assertNotIn('quantity',self.facts('本展では新作を公開。','関連イベント','作品300点を展示。'))
        facts=self.facts('本展では油彩、素描、版画など約100点の作品により、創作の軌跡をたどります。')
        self.assertEqual(facts['quantity']['points'],5)
        self.assertNotIn('structure',self.facts('本展では油彩、素描、版画を展示。'))
        self.assertIn('structure',self.facts('本展では油彩、素描、版画を展示し、画業の全貌に迫る。'))

    def test_external_lender_curator_and_same_claim(self):
        self.assertNotIn('loan', self.facts('本展は雪美術館所蔵の名品を精選。',venue='雪美術館'))
        self.assertIn('loan', self.facts('本展は東京富士美術館所蔵の名品を精選。',venue='雪美術館'))
        text = '本展では、美術史家松田氏の監修のもと、秋水美術館の所蔵作品を中心に展示。'
        self.assertTrue({'loan','collaboration'} <= self.facts(text,venue='雪美術館').keys())
        text = '本展では、秋水美術館の協力を得て秋水美術館の所蔵作品を中心に展示。'
        self.assertNotIn('collaboration',self.facts(text,venue='雪美術館'))

    def test_new_works_and_archives_require_current_show_evidence(self):
        self.assertIn('key_work',self.facts('本展では連作の全点を公開。'))
        self.assertNotIn('key_work',self.facts('前回の展示で代表作《空》を公開。'))
        self.assertIn('research',self.facts('本展では資料を活用して演出術を分析。'))
        self.assertIn('commission',self.facts('本展ではレジデンスを経て、その成果をもとに新作を発表。'))
        self.assertIsNotNone(related_event({},[{'title':'上映イベント 「フィルム」'}]))
        self.assertTrue(collection({'title_original':'コレクションハイライト'}))

    def test_review_can_only_gain_a_distinct_first_retrospective(self):
        from backend.exhibition_priority import edition_facts
        intro={'url':'https://museum.example/x','paragraphs':['画家の日本初回顧展を開催する。']}
        for quote,n in [('本展は油彩の展示。',2),('本展は国内初の回顧展。',1)]:
            review={'facts':[{'points':12,'quote':quote,'url':intro['url']}]}
            self.assertEqual(len(edition_facts([intro],[],review)),n)

    def test_featured_work_and_archival_method_are_not_just_a_caption(self):
        self.assertIn('key_work',self.facts('画家《朝》をはじめ、同時代の作品をとおして風景を紹介。'))
        self.assertNotIn('key_work',self.facts('画家《朝》をはじめ、展示室の作品を撮影した。'))
        self.assertIn('research',self.facts('本展は映画の編集手法を展示空間へ展開し、写真や資料を組み合わせて紹介する。'))
        self.assertNotIn('description',self.facts('人気の展示を一目見ようと、友人とともに週末の美術館まで足を運んでみました。'))
