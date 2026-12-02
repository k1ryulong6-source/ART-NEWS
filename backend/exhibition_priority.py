"""Programme evidence and display groups for the exhibition catalogue."""
import json
import re
import unicodedata
from collections import defaultdict
from statistics import median

from .exhibition_signals import ARTISTS, VENUES, ArtistIndex, ReportIndex, VenueRegister, load_entries, title_core
from .exhibitions import normalized
from .storage import ROOT

POLICY = ROOT / 'config/exhibition-priority.json'
FACTS = ROOT / 'config/exhibition-programme-facts.json'
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
RETROSPECTIVE = re.compile(r'回顧展|\bretrospective\b', re.I)
REGULAR_COLLECTION = re.compile(r'^(?:\[[^\]]{1,22}\]\s*)?(?:所蔵作品(?:展|展示)\s*)?(?:(?:MOMAT|MOT|TOP|常設)?\s*コレクション(?:展|展示|ルーム|ギャラリー|[\s：:ⅠⅡⅢIV0-9「]|$)|常設(?:展|展示))', re.I)
NIGHT_EVENT = re.compile(r'^(?:ZEN NIGHT TOKYO|ナイトミュージアム|ミュージアムナイト|夜間開館|夜間特別開館|特別夜間開館|ナイトツアー|Museum Night|Night at the Museum)', re.I)
VENUE_POINTS = {'S': 25, 'A': 18, 'B': 10, 'C': 6, 'D': 2}
AXES = [('场馆分量', 25), ('展览事实', 40), ('艺术家分量', 20), ('独立报道', 15)]
PROGRAMME_FACTS = (
    (8, '在指定地区首次或时隔多年举办的大型个展。', re.compile(
        r'(?:本展(?:覧会)?|この展覧会)[はが][^。！？]{0,145}?(?:初の|\d+年ぶり(?:の|となる))'
        r'[^。！？]{0,30}?大規模[^。！？]{0,15}?(?:個展|回顧展|展)(?:です|となり|となる|であり|を開催)')),
    (6, '馆方确认本届是大型回顾展或大型个展。', re.compile(
        r'(?:本展(?:覧会)?|この展覧会)[はが][^。！？]{0,145}?'
        r'(?:大回顧展|大規模[^。！？]{0,15}?(?:回顧展|個展))(?:です|となり|となる|であり|を開催)')),
)
EVENT_LABELS = {'講座': '讲座', '連続講座': '讲座', '講演会': '讲座', 'トークイベント': '讲座',
                'ワークショップ': '工作坊', 'シンポジウム': '座谈会', 'ギャラリートーク': '讲座',
                'アーティストトーク': '讲座', 'ナイトイベント': '夜间活动', '朗読会': '朗读会'}
EVENT_TITLE = re.compile(r'^(' + '|'.join(EVENT_LABELS) + r'|workshop|talk|lecture)(?:[\s:：「『【(]|$)', re.I)
EXHIBITION_TITLE = re.compile(r'展示|展覧会|企画展|特別展|個展|回顧展|作品展|美術展')
EXHIBIT_CONTEXT = re.compile(r'本展|展示|出品|本企画|展覧会')
PUBLISHER_ATTRIBUTION = re.compile(r'^(?:[（(【]\s*)?(?:公式サイト|主催者発表|主催者提供)(?:から|より)?(?:\s*[）)】])?\s*$')
FACT_PATTERNS = (
    (8, '集中借展或原作首次赴展。', re.compile(r'(?:借用|借り受け|来日|一堂に|集結|初公開|初出品)')),
    (6, '展览作品与史料共同构成策展。', re.compile(r'(?:作品|原画).{0,38}(?:資料|史料)|(?:資料|史料).{0,38}(?:作品|原画)')),
    (6, '有明确的合作策展或共同组织。', re.compile(r'共同(?:企画|開催|主催|キュレーション)|国際共同')),
    (10, '本届展览跨越多个创作时期，有系统回顾。', re.compile(r'初期.{0,60}(?:晩年|最新作|現在)|(?:画業|活動|創作|生涯|全貌).{0,26}(?:振り返|たど|一望|展観|紹介|迫る|紹介する)')),
    (6, '时隔多年公开展出，或首次在日本系统呈现。', re.compile(r'\d{2,3}年ぶり|日本(?:で|では|の)?初.{0,20}(?:回顧|大規模|本格)|初めて.{0,12}日本で(?:公開|展示)')),
    (6, '说明展览编排的章节或策展方法。', re.compile(r'\d+つの(?:章|テーマ)|第[1-9]章.{0,25}第[2-9]章|章で併置|章で構成|(?:明治|昭和|平安|江戸)から.{0,15}まで')),
    (8, '本届陈列含指定国宝或重要文化财。', re.compile(r'(?:国宝|重要文化財).{0,75}(?:公開|出品|展示|紹介)|(?:公開|出品|展示|紹介).{0,45}(?:国宝|重要文化財)')),
)
WORK_COUNT = re.compile(r'(?<!\d)(?:約|およそ|全)?\s*(\d{1,4})\s*(?:余|あまり)?\s*(?:点|作品|件)')


def edition_text(title):
    return unicodedata.normalize('NFKC', title or '').strip(' 「『【')


def observations(row):
    return row.get('evidence') or [{
        'title': row.get('title_original'), 'url': row.get('evidence_url'), 'source': row.get('source_id'),
        'official': row.get('official'),
    }]


def related_event(row, evidence):
    if row.get('related_event'):
        return row['related_event']
    for item in evidence:
        title = edition_text(item.get('title'))
        if NIGHT_EVENT.search(title):
            return '夜间活动'
        label = EVENT_TITLE.match(title)
        if label and not EXHIBITION_TITLE.search(title[:label.end()]):
            return EVENT_LABELS.get(label[1], '相关活动')
        if row.get('start_date') == row.get('end_date') and row.get('start_date') and not EXHIBITION_TITLE.search(title):
            for tag in item.get('labels', []):
                if tag in EVENT_LABELS:
                    return EVENT_LABELS[tag]
    return None


def collection(row):
    title = title_core(edition_text(row.get('title_original')))
    venue = edition_text(row.get('venue'))
    if venue and title.startswith(venue):
        title = title[len(venue):].lstrip()
    return 'permanent' in row.get('flags', ()) or bool(REGULAR_COLLECTION.match(title))


def edition_groups(items, venues, declared, artist_index):
    windows = defaultdict(list)
    for row in items:
        venue = venues[row['id']]
        place = (venue or {}).get('id') or row.get('venue_id')
        start, end = row.get('start_date') or '', row.get('end_date') or ''
        if place and DATE.fullmatch(start) and DATE.fullmatch(end) and not row.get('date_conflict'):
            windows[(place, start, end)].append(row)
        else:
            windows[('record', row['id'])].append(row)
    for rows in windows.values():
        groups = []
        for row in sorted(rows, key=lambda item: -len(title_core(item.get('title_original')))):
            key = normalized(title_core(row.get('title_original')))
            named_title = 4 <= len(key) < 6 and key in artist_index.aliases and len({
                artist['qid'] for artist in artist_index.aliases[key]}) == 1
            matches = []
            for group in groups:
                other = group[0]
                longest = normalized(title_core(other.get('title_original')))
                if declared.get(row['id']) and declared[row['id']] == declared.get(other['id']):
                    matches.append(group)
                elif ((len(key) >= 6 or named_title) and key in longest
                      and all(key in other_key or other_key in key for other_key in (
                          normalized(title_core(member.get('title_original'))) for member in group[1:]))
                      and related_event(row, observations(row)) == related_event(other, observations(other))):
                    matches.append(group)
            if len(matches) == 1:
                matches[0].append(row)
            else:
                groups.append([row])
        yield from groups


def matched_intros(members, introductions):
    official, public = [], []
    for row in members:
        intro = introductions.get(row['id'], {})
        if intro.get('status') != 'introduction':
            continue
        evidence = next((item for item in observations(row) if item.get('url') == intro.get('url')
                         and item.get('source') == intro.get('source') and not item.get('shared_index_url')), None)
        if evidence:
            (official if evidence.get('official') else public).append(intro)
    return official, public


def current_programme(intros, members):
    choices = {}
    largest_count = 0
    for intro in intros:
        url = intro['url']
        lines = intro['paragraphs'][:14]
        if not lines:
            continue
        sentences = [s.strip() for line in lines for s in re.split(r'(?<=[。！？])', line) if s.strip()]
        first = next((s for s in sentences if len(s) >= 36 and EXHIBIT_CONTEXT.search(s)), None)
        facts = []
        if first:
            facts.append({'points': 2, 'reason': '正文说明本届展览内容。', 'quote': first, 'url': url})
        for points, reason, pattern in PROGRAMME_FACTS + FACT_PATTERNS:
            quote = next((s for s in sentences if EXHIBIT_CONTEXT.search(s) and pattern.search(edition_text(s))), None)
            if quote and not any(f['points'] == 8 and f['quote'] == quote for f in facts):
                facts.append({'points': points, 'reason': reason, 'quote': quote, 'url': url})
        for sentence in sentences:
            words = edition_text(sentence)
            if not EXHIBIT_CONTEXT.search(words):
                continue
            quantities = [int(n) for n in WORK_COUNT.findall(words)]
            n = max(quantities, default=0)
            if n >= 20 and n > largest_count:
                largest_count = n
                choices['quantity'] = {'points': 16 if n >= 100 else 12 if n >= 50 else 6,
                                       'reason': f'正文注明本届展出约 {n} 件作品或资料。',
                                       'quote': sentence, 'url': url}
        for fact in facts:
            choices.setdefault(fact['reason'], fact)
    if choices:
        return list(choices.values())
    for row in members:
        for item in observations(row):
            title = item.get('title') or ''
            if item.get('official') and not item.get('shared_index_url') and RETROSPECTIVE.search(title):
                return [{'points': 4, 'reason': '馆方展名明确标为回顾展。', 'quote': title, 'url': item['url']}]
    return []


def add_recommendations(items, policy=None, *, introductions=None, news=(), sources=(), venues=None, artists=None):
    """Score complete editions without replacing the reading IDs kept in the catalogue."""
    register = VenueRegister(load_entries(VENUES, 'venues') if venues is None else venues)
    artist_index = ArtistIndex(load_entries(ARTISTS, 'artists') if artists is None else artists)
    press = ReportIndex(news, sources)
    overrides = load_entries(POLICY, 'overrides') if policy is None else policy.get('overrides', [])
    for override in overrides:
        if type(override.get('delta')) is not int or abs(override['delta']) > 20 or not override.get('reason'):
            raise ValueError('invalid_exhibition_score_override')
    reviewed = load_entries(FACTS, 'programmes') if policy is None else policy.get('programme_facts', [])
    reviews = {}
    for review in reviewed:
        if not review['facts'] or any(
            type(fact['points']) is not int or fact['points'] <= 0 or not all(fact.get(key) for key in ('reason','quote','url'))
            for fact in review['facts']
        ):
            raise ValueError('invalid_exhibition_programme_fact')
        for id in review['ids']:
            reviews[id] = review
    declared = {id: review['ids'][0] for id, review in reviews.items() if id in items
                and (items[id].get('start_date'), items[id].get('end_date')) == (review['start_date'], review['end_date'])}
    venue_matches = {id: register.match(row) for id, row in items.items()}
    scored, samples = [], defaultdict(list)
    for group in edition_groups(items.values(), venue_matches, declared, artist_index):
        ordered = sorted(group, key=lambda row: (not row.get('official'), -len(observations(row)), not row.get('image_url'), row['id']))
        row = ordered[0]
        evidence = [item for member in group for item in observations(member)]
        label = related_event(row, evidence)
        if len(group) > 1:
            for member in group:
                member['duplicate_group'] = row['id']
                own_urls = {item['url'] for item in observations(member) if item.get('url')}
                others = {it['url']:it for it in evidence if it.get('url') and it['url'] not in own_urls}
                member['related_sources'] = [{key: val[key] for key in ('url','source','official','date_text') if key in val}
                                             for val in others.values()]
        if label:
            for member in group:
                member['recommendation'], member['related_event'] = None, label
            continue
        venue = venue_matches[row['id']]
        level = (venue or {}).get('tier')
        review = next((reviews[m['id']] for m in ordered if m['id'] in declared), None)
        official, public = matched_intros(ordered, introductions or {})
        is_collection = any(collection(member) for member in group)
        m, reports = press.match(ordered, venue, evidence)
        primary_facts = current_programme(official, ordered) if official else []
        if is_collection:
            facts = []
        elif review:
            facts = review['facts']
        else:
            facts = current_programme(official + public + reports, ordered)
        programme = min(40, sum(fact['points'] for fact in facts))
        if not is_collection and level and (review or primary_facts):
            samples[level].append(min(40, sum(fact['points'] for fact in (review['facts'] if review else primary_facts))))
        text = [p for intro in official for p in intro['paragraphs']]
        text.extend(p for intro in public if any(PUBLISHER_ATTRIBUTION.fullmatch(p.strip())
                                                for p in intro['paragraphs'][-4:])
                    for p in intro['paragraphs'])
        if review:
            text.extend(fact['quote'] for fact in review['facts'])
        a, people, artist_status = artist_index.score(ordered, text)
        scored.append((ordered, level, is_collection, facts, programme, a, people, artist_status, m,
                       [report['url'] for report in reports], bool(review)))
    estimates = {tier: median(points) * 0.5 for tier, points in samples.items()}
    for rows, level, is_collection, facts, p, a, people, artist_status, m, reports, verified in scored:
        provisional = not (facts or is_collection)
        if provisional:
            p = estimates.get(level, 0)
        v = VENUE_POINTS.get(level, 0)
        ids = {row['id'] for row in rows}
        overrides_for_show = [o for o in overrides if ids.intersection(o['ids'])]
        delta = max(-20, min(20, sum(o['delta'] for o in overrides_for_show)))
        score = min(100, max(0, round(v + p + a + m + delta, 2)))
        if is_collection:
            tier, category = 0 if any('permanent' in r.get('flags', ()) for r in rows) else 1, 'regular'
        elif score >= 60:
            tier, category = 3, 'major'
        elif level in ('C', 'D'):
            tier, category = 1, 'gallery'
        elif score >= 35:
            tier, category = 2, 'worth'
        else:
            tier, category = 1, 'regular'
        rec = {
            'tier': tier, 'group': category, 'importance_score': score, 'venue_tier': level,
            'importance_assessment': [{'label': label, 'weight': weight, 'points': value}
                                      for (label, weight), value in zip(AXES, (v, p, a, m), strict=True)],
            'provisional': provisional, 'programme_facts': facts, 'reports': reports,
            'artists': [person['name'] for person in people], 'artist_status': artist_status,
            'artist_evidence': ' · '.join(f"{person['name']}（{person['sitelinks']} 个 Wikidata sitelinks）" for person in people),
            'artist_url': 'https://www.wikidata.org/wiki/' + people[0]['qid'] if people else None,
            'reason': facts[0]['reason'] if facts else '', 'url': facts[0]['url'] if facts else None,
            'dates_verified': verified, 'manual_delta': delta, 'manual_reasons': [o['reason'] for o in overrides_for_show],
        }
        for row in rows:
            row['recommendation'] = rec
    return venue_matches
