"""Measure contribution within the observed corpus. Never infer worldwide recall."""
from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from .attention_units import reserved_units
from .news_groups import news_groups, published_at
from .priority import reference_time


def contribution(snapshot, config, audit, priorities, *, days=30):
    instant = reference_time(snapshot['snapshot_at'])
    catalog = {row['id']: row for row in config['sources'] if row.get('enabled')}
    units = reserved_units(catalog)
    reports = {s['source_id']: s for s in audit.get('sources', [])}
    states = {s['id']: s for s in snapshot.get('source_status', [])}
    groups = news_groups(snapshot['content'])
    publishers = defaultdict(set)
    by_source = defaultdict(list)
    undated = defaultdict(int)
    for row in snapshot['content']:
        source = row['source_id']
        if source not in catalog or row.get('is_demo'):
            continue
        stamp = published_at(row)
        if not stamp:
            undated[source] += 1
        elif instant - timedelta(days=days) <= stamp <= instant:
            story = groups.get(row['id'], row['id'])
            publishers[story].add(source)
            by_source[source].append((story, row))
    details = []
    for key, source in catalog.items():
        rows = by_source[key]
        stories = {story for story, _ in rows}
        single = sum(len(publishers[s]) == 1 for s in stories)
        important = {s for s, row in rows if priorities.get(row['id'], {}).get('importance') == 'high'}
        bodies = sum(row.get('article_status') == 'collected' and bool(row.get('article_blocks_json')) for _, row in rows)
        partial = sum(row.get('article_status') == 'partial' and bool(row.get('article_blocks_json')) for _, row in rows)
        restricted = sum(row.get('article_status') == 'restricted' for _, row in rows)
        state = states.get(key, {})
        last_run = state.get('last_run') or {}
        check = reports.get(key, {}).get('status', 'not_checked')
        protected = [unit['id'] for unit in units if key in unit['source_ids']]
        action = 'retain'
        if source.get('season_end') and instant.astimezone(ZoneInfo(source['timezone'])).date().isoformat() > source['season_end']:
            action = 'season_ended'
        elif last_run.get('status') == 'failed' or check in ('partial', 'failed'):
            action = 'repair_collection'
        elif not state.get('last_success_at'):
            action = 'verify_first_run'
        elif len(rows) >= 10 and partial > bodies:
            action = 'check_partial_text'
        elif len(rows) >= 10 and not bodies:
            action = 'check_body_access'
        elif (not protected and source.get('source_type') == 'media' and source.get('adapter') == 'rss'
              and len(rows) >= 30 and single == 0 and not important and check == 'checked'):
            action = 'review_overlap'
        details.append(dict(source_id=key, dated_records=len(rows), collected_bodies=bodies, partial_bodies=partial,
                            restricted=restricted, stories=len(stories),
                            single_source_stories=single, important_stories=len(important), undated_inventory=undated[key],
                            last_success_at=state.get('last_success_at'), last_status=last_run.get('status'),
                            list_check=check, attention_units=protected, action=action))
    return dict(snapshot_at=snapshot['snapshot_at'], days=days, dated_records=sum(map(len, by_source.values())),
                observed_stories=len(publishers), sources=details,
                limitation='按发布时间统计。仅限站内可识别的同题，一家来源不代表全球独家。未标日期的馆方公告和日历另计，不自动停源。')
