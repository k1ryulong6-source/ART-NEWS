"""Programme evidence and display groups for the exhibition catalogue."""
import json
import re
import unicodedata
from collections import defaultdict
from statistics import median_low
from urllib.parse import urlsplit

from .exhibitions import normalized
from .storage import ROOT

POLICY = ROOT / 'config/exhibition-priority.json'
SEASONAL_PREFIX = re.compile(r'^(?:(?:春|夏|秋|冬)(?:季)?の)?(?:特別企画展|特別陳列|特別展|企画展|展覧会)[\s:・「『【(\[]*')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
RETROSPECTIVE = re.compile(r'回顧展|\bretrospective\b', re.I)
PROGRAMME_FACTS = (
    (8, '在指定地区首次或时隔多年举办的大型个展。', re.compile(
        r'(?:本展(?:覧会)?|この展覧会)[はが][^。！？]{0,145}?(?:初の|\d+年ぶり(?:の|となる))'
        r'[^。！？]{0,30}?大規模[^。！？]{0,15}?(?:個展|回顧展|展)(?:です|となり|となる|であり|を開催)')),
    (6, '馆方确认本届是大型回顾展或大型个展。', re.compile(
        r'(?:本展(?:覧会)?|この展覧会)[はが][^。！？]{0,145}?'
        r'(?:大回顧展|大規模[^。！？]{0,15}?(?:回顧展|個展))(?:です|となり|となる|であり|を開催)')),
)
EVENT_LABELS = {'講座': '讲座', '連続講座': '讲座', '講演会': '讲座', 'トークイベント': '讲座',
                'ワークショップ': '工作坊', 'シンポジウム': '座谈会'}
EVENT_TITLE = re.compile(r'^(' + '|'.join(EVENT_LABELS) + r')(?:[\s:「『【(]|$)')
EXHIBITION_TITLE = re.compile(r'展示|展覧会|企画展|特別展|個展|回顧展|作品展|美術展')


def edition_text(title):
    return unicodedata.normalize('NFKC', title or '').strip(' 「『【')


def edition_key(row, review):
    start, end = row.get('start_date') or '', row.get('end_date') or ''
    title = normalized(SEASONAL_PREFIX.sub('', edition_text(row.get('title_original'))))
    if row.get('venue_id') and DATE.fullmatch(start) and DATE.fullmatch(end) and not row.get('date_conflict'):
        if review and len(review['ids']) > 1:
            return 'review', review['ids'][0], row['venue_id'], start, end
        if len(title) >= 8:
            return 'edition', row['venue_id'], start, end, title
    return 'record', row['id']


def observations(row):
    return row.get('evidence') or [{
        'title': row.get('title_original'), 'url': row.get('evidence_url'), 'source': row.get('source_id'),
        'official': row.get('official'),
    }]


def hosts(evidence):
    return {host.removeprefix('www.') for item in evidence
            if (host := urlsplit(item.get('url') or '').hostname)}


def related_event(row, evidence):
    if not row.get('start_date') or row['start_date'] != row.get('end_date'):
        return None
    for item in evidence:
        title = edition_text(item.get('title'))
        if EXHIBITION_TITLE.search(title):
            continue
        label = EVENT_TITLE.match(title)
        if label:
            return EVENT_LABELS[label[1]]
        for tag in item.get('labels', []):
            if tag in EVENT_LABELS:
                return EVENT_LABELS[tag]
    return None


def venue_level(row, venue_levels):
    key = normalized(row.get('venue_name') or row.get('venue') or '')
    if not key:
        return None
    if key in venue_levels:
        return venue_levels[key]
    return 'B' if re.search(r'美術館|博物館|ミュージアム|museum', key, re.I) else 'D'


def official_programme(members, introductions):
    for row in members:
        intro = introductions.get(row['id'], {})
        if intro.get('status') != 'introduction':
            continue
        url, source = intro.get('url'), intro.get('source')
        if not url or not source or not any(
            item.get('official') and not item.get('shared_index_url')
            and item.get('url') == url and item.get('source') == source
            for item in observations(row)
        ):
            continue
        text = ' '.join(edition_text(p) for p in intro.get('paragraphs', [])[:12])
        for points, reason, pattern in PROGRAMME_FACTS:
            if pattern.search(text):
                return url, [{'points': points, 'reason': reason}, {'points': 2, 'reason': '场馆介绍确认明确的展览主题。'}]
        if len(text) >= 80:
            return url, [{'points': 2, 'reason': '馆方刊载本届展览的专题介绍。'}]
    return None, []


def programme_grade(members, evidence, review, introductions, policy, venue_levels, typical):
    row = members[0]
    settings = policy['importance']
    dimensions = settings['dimensions']
    venue = venue_level(row, venue_levels)
    venue_points = settings['venue_points'].get(venue, 0)
    url, facts = (review['url'], review['facts']) if review else official_programme(members, introductions)
    if not facts:
        match = next((item for item in evidence if item.get('official') and not item.get('shared_index_url')
                      and RETROSPECTIVE.search(edition_text(item.get('title')))), None)
        if match:
            url, facts = match['url'], [{'points': 4, 'reason': '馆方展名明确标为回顾展。'}]
    review = review or {}
    reports = list(dict.fromkeys(review.get('reports', [])))
    independent_hosts = hosts({'url': report} for report in reports) - hosts([{'url': url}])
    press_points = settings['report_points'][min(len(independent_hosts), len(settings['report_points']) - 1)]
    artist_points = review.get('artist_points', 0)
    provisional = not facts
    programme = sum(fact['points'] for fact in facts) if facts else typical.get(venue, 0)
    programme = min(programme, dimensions['programme']['weight'])
    base = venue_points + artist_points + press_points
    if provisional:
        programme = min(programme, settings['provisional_fact_max'], max(0, settings['major_min'] - 1 - base))
    points = {'venue': venue_points, 'programme': programme, 'artist': artist_points, 'media': press_points}
    assessment = [{'label': dim['label'], 'weight': dim['weight'], 'points': points[key]}
                  for key, dim in dimensions.items()]
    score = sum(points.values())
    if any('permanent' in item.get('flags', ()) for item in members):
        tier, group = 0, 'regular'
    elif score >= settings['major_min']:
        tier, group = 3, 'major'
    elif venue in ('C', 'D'):
        tier, group = 1, 'gallery'
    elif score >= settings['thematic_min']:
        tier, group = 2, 'worth'
    else:
        tier, group = 1, 'regular'
    return {
        'tier': tier, 'group': group, 'importance_score': score, 'importance_assessment': assessment,
        'venue_tier': venue, 'provisional': provisional, 'programme_facts': facts, 'reports': reports,
        'artists': review.get('artists', []), 'artist_evidence': review.get('artist_evidence'),
        'artist_url': review.get('artist_url'),
        'reason': review.get('reason') or (facts[0]['reason'] if facts else ''),
        'url': url, 'dates_verified': bool(review and review.get('dates_verified', True)),
    }


def add_recommendations(items, policy=None, *, introductions=None):
    """Annotate public copies while retaining every source row and its reading URL."""
    if policy is None or 'importance' not in policy:
        policy = {**json.loads(POLICY.read_text(encoding='utf-8')), **(policy or {})}
    scoring = policy['importance']
    weights = [axis['weight'] for axis in scoring['dimensions'].values()]
    if (sum(weights) != 100 or any(type(weight) is not int or weight <= 0 for weight in weights)
            or not 0 < scoring['thematic_min'] < scoring['major_min'] <= 100):
        raise ValueError('invalid_exhibition_importance_weights_or_thresholds')
    introductions = introductions or {}
    venue_levels = {normalized(venue): level for level, venues in policy['venues'].items() for venue in venues}
    by_level = defaultdict(list)
    for review in policy['verified_programmes']:
        venue = venue_level(review, venue_levels)
        facts = review['facts']
        if not facts or any(type(fact['points']) is not int or fact['points'] <= 0 or not fact.get('reason') for fact in facts):
            raise ValueError('invalid_exhibition_programme_facts')
        if not 0 <= review.get('artist_points', 0) <= scoring['dimensions']['artist']['weight']:
            raise ValueError('invalid_exhibition_artist_points')
        by_level[venue].append(sum(fact['points'] for fact in facts))
    typical = {level: median_low(samples) for level, samples in by_level.items() if level}
    reviews = {identifier: entry for group in ('verified_programmes', 'related_events')
               for entry in policy[group] for identifier in entry['ids']}
    groups = defaultdict(list)
    for row in items.values():
        review = reviews.get(row['id'])
        if review and (review['start_date'], review['end_date']) != (row.get('start_date'), row.get('end_date')):
            review = None
        groups[edition_key(row, review)].append((row, review))
    for group in groups.values():
        members = [row for row, _ in group]
        evidence = [item for row in members for item in observations(row)]
        ordered = sorted(members, key=lambda row: (
            not row.get('official'), -len(observations(row)), not row.get('image_url'),
            not (set(row.get('types', ())) - {'other'}), row['id'],
        ))
        review = next((review for _, review in group if review), None)
        label = (review or {}).get('label') or related_event(ordered[0], evidence)
        recommendation = programme_grade(ordered, evidence, review, introductions, policy, venue_levels, typical) if not label else None
        for row in members:
            row['recommendation'] = recommendation
            if len(members) > 1:
                row['duplicate_group'] = ordered[0]['id']
                own_urls = {item.get('url') for item in observations(row)}
                others = {item['url']: item for item in evidence if item.get('url') and item['url'] not in own_urls}
                row['related_sources'] = [{key: item[key] for key in ('url', 'source', 'official', 'date_text') if key in item}
                                          for item in others.values()]
            if label:
                row['related_event'] = label
