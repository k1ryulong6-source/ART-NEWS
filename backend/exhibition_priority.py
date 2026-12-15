"""Programme evidence and display groups for the exhibition catalogue."""
import re
import unicodedata
from collections import defaultdict
from statistics import median

from .exhibition_signals import ARTISTS, VENUES, ArtistIndex, ReportIndex, VenueRegister, edition_titles, load_entries, same_edition, title_core, venue_name_key
from .exhibition_programme import RARITY, programme_evidence
from .storage import ROOT

POLICY = ROOT / 'config/exhibition-priority.json'
FACTS = ROOT / 'config/exhibition-programme-facts.json'
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
RETROSPECTIVE = re.compile(r'回顧展|\bretrospective\b', re.I)
NAMED_COLLECTION = re.compile(r'^(?:MOMAT|MOT)\s*コレクション(?:[\s:「」・]|$)', re.I)
REGULAR_COLLECTION = re.compile(
    r'常設(?:展|展示)|(?:所蔵(?:品|作品)|館蔵品|収蔵品)(?:展|展示)|'
    r'コレクション(?:展|展示|ハイライト|ルーム|ギャラリー|選|ing)|'
    r'^(?:(?:MOMAT|MOT|TOP)\s*)?コレクション(?:[\s:ⅠⅡⅢIV0-9「]|$)|'
    r'(?:第\s*)?(?:[0-9]+|[IVX]+|[一二三四五六七八九十]+)\s*期(?:\b|[：:・、\s]|$)|'
    r'^特集(?:展示|陳列|[\s:「『]|$)|毎月\s*\d{1,2}(?:日|のつく日)', re.I)
SPECIAL_COLLECTION = re.compile(r'特別展|特別企画展|企画展|周年記念|ゴールドマン[ ・]*コレクション')
COLLECTION_OWNER = re.compile(r'([^\s「」『』:―、]{2,30}(?:美術館|博物館|財団))\s*(?:の|所蔵の?)?\s*(?=コレクション|所蔵|収蔵)')
NIGHT_EVENT = re.compile(r'^(?:ZEN NIGHT TOKYO|ナイトミュージアム|ミュージアムナイト|夜間開館|夜間特別開館|特別夜間開館|ナイトツアー|Museum Night|Night at the Museum)', re.I)
VENUE_POINTS = {'S': 25, 'A': 18, 'B': 10, 'C': 6, 'D': 2}
AXES = [('场馆分量', 25), ('展览事实', 40), ('艺术家分量', 20), ('独立报道', 15)]


EVENT_LABELS = {'講座': '讲座', '連続講座': '讲座', '講演会': '讲座', 'トークイベント': '讲座',
                'ワークショップ': '工作坊', 'シンポジウム': '座谈会', 'ギャラリートーク': '讲座',
                'アーティストトーク': '讲座', 'ナイトイベント': '夜间活动', '朗読会': '朗读会', '講演': '讲座', '講演と対談': '讲座', '上映会': '放映', '上映イベント': '放映',
                'ナイトツアー': '夜间活动'}
EVENT_TITLE = re.compile(r'^(?:連動|関連|記念|公開)?(?:第\d+回[\s:：]*)?(' + '|'.join(EVENT_LABELS) + r'|workshop|talk|lecture)(?:[\s:：「『【(]|$)', re.I)
EXHIBITION_TITLE = re.compile(r'展示|展覧会|企画展|特別展|個展|回顧展|作品展|美術展')


PUBLISHER_ATTRIBUTION = re.compile(r'^(?:[（(【]\s*)?(?:公式サイト|主催者発表|主催者提供)(?:から|より)?(?:\s*[）)】])?\s*$')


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
        title = title_core(unicodedata.normalize('NFKC', item.get('title') or '')).lstrip('「『')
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


def special_collection(row):
    title = edition_text(row.get('title_original'))
    venue = venue_name_key(row.get('venue'))
    return bool(SPECIAL_COLLECTION.search(title)) or any(
        venue and venue_name_key(owner[1]) not in venue and not re.search(r'本館|当館', owner[1])
        for owner in COLLECTION_OWNER.finditer(title)
    )


def named_collection(row):
    return bool(NAMED_COLLECTION.match(title_core(unicodedata.normalize('NFKC', row.get('title_original') or ''))))


def collection(row):
    if named_collection(row):
        return True
    if special_collection(row):
        return False
    # Retain the actual rotation label, for example 特集展示, while
    # removing quotes and any bracketed announcement around it.
    title = unicodedata.normalize('NFKC', row.get('title_original') or '').strip()
    title = re.sub(r'^(?:【[^】]+】|\[[^\]]+\])\s*', '', title).strip('「」『』 ')
    venue = edition_text(row.get('venue'))
    if venue and title.startswith(venue):
        title = title[len(venue):].lstrip()
    return 'permanent' in row.get('flags', ()) or bool(REGULAR_COLLECTION.search(title))


def edition_window(row, venue):
    place = (venue or {}).get('id') or row.get('venue_id')
    start, end = row.get('start_date') or '', row.get('end_date') or ''
    if place and DATE.fullmatch(start) and DATE.fullmatch(end) and not row.get('date_conflict'):
        return place, start, end
    return 'record', row['id']


def edition_groups(items, venues, declared):
    windows = defaultdict(list)
    for row in items:
        windows[edition_window(row, venues[row['id']])].append(row)
    for rows in windows.values():
        signatures = {row['id']: edition_titles(row.get('title_original')) for row in rows}
        labels = {row['id']: related_event(row, observations(row)) for row in rows}
        groups = []
        for row in sorted(rows, key=lambda member: (-len(signatures[member['id']][0]), member['id'])):
            id = row['id']
            matching = []
            for group in groups:
                if any(labels[id] == labels[member['id']] and (
                    (declared.get(id) and declared[id] == declared.get(member['id']))
                    or same_edition(signatures[id], signatures[member['id']])
                ) for member in group):
                    matching.append(group)
            if not matching:
                groups.append([row])
                continue
            # Multiple strong links form one edition, e.g. a clean short
            # heading connects two versions with different subtitles.
            target, *others = matching
            target.append(row)
            for other in others:
                target.extend(other)
                groups.remove(other)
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
    facts = programme_evidence(intros, [row.get('venue') for row in members])
    if any(fact['kind'] == 'scope' for fact in facts):
        return facts
    for row in members:
        for item in observations(row):
            title = item.get('title') or ''
            if item.get('official') and not item.get('shared_index_url') and RETROSPECTIVE.search(title):
                return facts + [{'kind': 'scope', 'points': 4, 'reason': '馆方展名明确标为回顾展。', 'quote': title, 'url': item['url']}]
    return facts


def edition_facts(intros, members, review):
    automatic = current_programme(intros, members)
    if not review:
        return automatic
    # Do not add the same claim twice. Only augment historical reviews with
    # separate, newly documented debuts, including national first retrospectives.
    reviewed = review['facts']
    covered = {fact.get('kind') for fact in reviewed}
    covered.update(f['kind'] for f in programme_evidence(
        [{'url': fact['url'], 'paragraphs': [fact['quote']]} for fact in reviewed]))
    new_kinds = {'debut', 'access'}
    if not any(re.search(r'初|ぶり|回顧', fact['quote']) for fact in reviewed):
        if any(f['kind'] == 'return' and re.search(r'日本(?:で|では|の)?初(?:の)?回顧展', f['quote']) for f in automatic):
            new_kinds.add('return')
    return reviewed + [fact for fact in automatic if fact.get('kind') in new_kinds - covered
                       and not any(fact['quote'] in old['quote'] or old['quote'] in fact['quote'] for old in reviewed)]


def capped_facts(facts):
    remaining, rarity = 40, 20
    result = []
    for fact in facts:
        rare = fact.get('kind') in RARITY
        points = min(fact['points'], remaining, rarity if rare else remaining)
        if points:
            result.append({**fact, 'points': points})
            remaining -= points
            if rare:
                rarity -= points
    return result


def recommendation_group(level, score, is_collection):
    if is_collection:
        return 'regular'
    if score >= 60:
        return 'major'
    if level in ('C', 'D'):
        return 'gallery'
    return 'worth' if score >= 35 else 'regular'


def add_recommendations(items, policy=None, *, introductions=None, news=(), sources=(), venues=None, artists=None):
    """Score complete editions without replacing the reading IDs kept in the catalogue."""
    register = VenueRegister(load_entries(VENUES, 'venues') if venues is None else venues, items.values())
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
    for group in edition_groups(items.values(), venue_matches, declared):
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
        is_collection = any(named_collection(member) for member in group) or (
            any(collection(member) for member in group) and not any(special_collection(member) for member in group)
        )
        m, reports = press.match(ordered, venue, evidence)
        primary_facts = current_programme(official, ordered) if official else []
        if is_collection:
            facts = []
        else:
            articles = [entry for report in reports for entry in (report, *report['additional'])]
            facts = capped_facts(edition_facts(official + public + articles, ordered, review))
        programme = sum(fact['points'] for fact in facts)
        if not is_collection and level and (review or primary_facts):
            samples[level].append(sum(fact['points'] for fact in capped_facts(review['facts'] if review else primary_facts)))
        text = [p for intro in official for p in intro['paragraphs']]
        text.extend(p for intro in public if any(PUBLISHER_ATTRIBUTION.fullmatch(p.strip())
                                                for p in intro['paragraphs'][-4:])
                    for p in intro['paragraphs'])
        a, people, artist_status = artist_index.score(
            ordered, text, [p for intro in public for p in intro['paragraphs']],
        )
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
        category = recommendation_group(level, score, is_collection)
        tier = {'major': 3, 'worth': 2}.get(category, 1)
        if is_collection and any('permanent' in r.get('flags', ()) for r in rows):
            tier = 0
        qid = next((person['qid'] for person in people if person.get('qid')), None)
        rec = {
            'tier': tier, 'group': category, 'importance_score': score, 'venue_tier': level,
            'importance_assessment': [{'label': label, 'weight': weight, 'points': value}
                                      for (label, weight), value in zip(AXES, (v, p, a, m), strict=True)],
            'provisional': provisional, 'programme_facts': facts, 'reports': reports,
            'is_collection': is_collection,
            'artists': [person['name'] for person in people], 'artist_status': artist_status,
            'artist_credits': [{'name': person['name'], 'qid': person.get('qid'),
                                'status': 'matched' if person.get('qid') else 'no_wikidata'}
                               for person in people],
            'artist_evidence': ' · '.join(
                f"{person['name']}（{person['sitelinks']} 个 Wikidata sitelinks）" if person.get('qid') else
                f"{person['name']}（{'Wikidata 未找到同名条目' if person.get('lookup_status') == 'no_wikidata' else '待核对'}）"
                for person in people),
            'artist_url': 'https://www.wikidata.org/wiki/' + qid if qid else None,
            'reason': facts[0]['reason'] if facts else '', 'url': facts[0]['url'] if facts else None,
            'dates_verified': verified, 'manual_delta': delta, 'manual_reasons': [o['reason'] for o in overrides_for_show],
        }
        for row in rows:
            row['recommendation'] = rec
    return venue_matches
