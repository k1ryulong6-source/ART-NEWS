#!/usr/bin/env python3
"""Recompute the offline exhibition acceptance report for a Tokyo date."""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from random import Random
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.exhibition_assets import public_items
from backend.exhibition_details import read_details
from backend.exhibition_priority import (
    add_recommendations, collection, edition_window, named_collection, recommendation_group,
)
from backend.exhibition_programme import RARITY
from backend.exhibition_signals import VENUES, VenueRegister, edition_titles, load_entries, title_contains
from backend.exhibitions import read_catalog
from backend.snapshot_files import read_snapshot
from backend.storage import ROOT

FIELDS = ['id','展名','场馆','tier','V','P','A','M','总分','是否暂估','报道数','分组','艺术家']
ARTIST_AUDIT_SEED = 117
STATUS = {'cancelled','postponed','needs_confirmation','tentative'}


def comparison(active, items, snapshot, details, directory):
    """Replay scoring without reviewed facts or overrides. Do not mutate production rows."""
    rows = {key: {k: v for k, v in row.items() if k not in
                  ('recommendation', 'duplicate_group', 'related_sources')} for key, row in items.items()}
    add_recommendations(rows, policy={}, introductions=details['entries'],
                        news=snapshot['content'], sources=snapshot['sources'])
    auto_counts, trial_counts = Counter(), Counter()
    changed = 0
    with (directory / 'exhibition-comparison.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['id','展名','场馆','总分','分组','自动分','自动分组','试算场馆','试算策展','试算稀缺性',
                         '艺术家','独立报道','五项试算分','五项试算分组','自动事实与出处'])
        for row in active:
            rec = row['recommendation']
            auto = rows[row['id']]['recommendation']
            level = auto['venue_tier']
            _, p, a, m = [axis['points'] for axis in auto['importance_assessment']]
            v = {'S':20, 'A':15, 'B':9, 'C':5, 'D':2}.get(level, 0)
            rarity = sum(f['points'] for f in auto['programme_facts'] if f.get('kind') in RARITY)
            curation = min(25, p - rarity)
            score = round(v + curation + rarity + a + m, 2)
            group = recommendation_group(level, score, auto['is_collection'])
            auto_counts[auto['group']] += 1
            trial_counts[group] += 1
            changed += rec['group'] != auto['group']
            writer.writerow([row['id'],row['title_original'],row.get('venue'),rec['importance_score'],rec['group'],
                             auto['importance_score'],auto['group'],v,curation,rarity,a,m,score,group,
                             json.dumps(auto['programme_facts'], ensure_ascii=False, separators=(',',':'))])
    return {'automatic': dict(auto_counts), 'changed_groups': changed, 'five_axis_trial': dict(trial_counts)}


def reports(day, directory, *, compare=False):
    catalogue = read_catalog()
    snapshot = read_snapshot(ROOT/'data/live.json')
    details = read_details()
    items = public_items(catalogue,snapshot['events'],details=details,news=snapshot['content'],
                         sources=snapshot['sources'])
    register = VenueRegister(load_entries(VENUES,'venues'), items.values())
    unmatched = defaultdict(list)
    windows = defaultdict(list)
    for row in items.values():
        if row.get('country') == 'JP' and not register.match(row):
            unmatched[(row.get('venue') or '',row.get('prefecture') or '')].append(row['id'])
    directory.mkdir(parents=True,exist_ok=True)
    (directory/'venue-unmatched.json').write_text(json.dumps({
        'catalogue_generated_at':catalogue['generated_at'],
        'unmatched':[{'name':name,'prefecture':pref or None,'count':len(ids),'exhibition_ids':ids}
                     for (name,pref),ids in sorted(unmatched.items())]
    },ensure_ascii=False,indent=2)+'\n')
    live = [row for row in items.values() if row.get('country')=='JP' and row.get('date_precision')=='day'
            and row.get('status') not in STATUS and (row.get('start_date') or '9999')<=day<=(row.get('end_date') or '')]
    active = [row for row in live if row.get('recommendation') and row.get('duplicate_group',row['id'])==row['id']]
    active.sort(key=lambda row:(-row['recommendation']['importance_score'],row['id']))
    counters = Counter({key: 0 for key in ('major', 'worth', 'gallery', 'regular', 'artist_auto',
                                           'artist_matched', 'artist_no_wikidata', 'artist_lookup_pending',
                                           'report_auto', 'exactly_35', 'worth_collection', 'worth_event',
                                           'venue_tier_missing', 'collection_regular', 'collection_named_regular')})
    credits = defaultdict(list)
    with (directory/'exhibition-scores.csv').open('w',encoding='utf-8',newline='') as stream:
        writer = csv.writer(stream,lineterminator='\n')
        writer.writerow(FIELDS)
        for row in active:
            rec=row['recommendation']
            v,p,a,m=[x['points'] for x in rec['importance_assessment']]
            writer.writerow([row['id'],row['title_original'],row.get('venue'),rec['venue_tier'],v,p,a,m,
                             rec['importance_score'],'是' if rec['provisional'] else '否',len(rec['reports']),
                             rec['group'], ' / '.join(rec['artists'])])
            counters[rec['group']] += 1
            counters['provisional'] += int(rec['provisional'])
            counters['specific_facts'] += int(any(f.get('kind') != 'description' for f in rec['programme_facts']))
            counters['artist_auto'] += a > 0
            counters['artist_' + rec['artist_status']] += 1
            counters['report_auto'] += m > 0
            counters['exactly_35'] += rec['importance_score'] == 35
            counters['worth_collection'] += rec['group']=='worth' and collection(row)
            counters['venue_tier_missing'] += rec['venue_tier'] is None
            counters['collection_regular'] += collection(row) and rec['group']=='regular' and p == 0
            counters['collection_named_regular'] += named_collection(row) and rec['group']=='regular' and p == 0
            for person in rec['artist_credits']:
                credits[person['status']].append({
                    **person, 'id': row['id'], 'title': row['title_original'], 'venue':row.get('venue'),
                    'url': row.get('evidence_url'),
                })
            counters['worth_event'] += rec['group']=='worth' and bool(row.get('related_event'))
            window = edition_window(row, register.match(row))
            if len(window) == 3:
                windows[window].append(row)
    similar, contained = [], []
    for rows in windows.values():
        for a, b in combinations(rows, 2):
            first, second = (edition_titles(row['title_original'])[0] for row in (a, b))
            ratio = SequenceMatcher(None, first, second, autojunk=False).ratio()
            pair = {'ids':[a['id'],b['id']], 'titles':[a['title_original'],b['title_original']], 'venue':a.get('venue')}
            if first and second and ratio >= 0.9:
                similar.append({**pair, 'ratio':round(ratio, 4)})
            if title_contains(first, second):
                contained.append(pair)
    rng = Random(ARTIST_AUDIT_SEED)
    sample = {}
    for status in ('matched', 'no_wikidata'):
        pool = sorted(credits[status], key=lambda credit: (credit['id'],credit['name']))
        sample[status] = rng.sample(pool, min(30, len(pool)))
    extra = {'comparison': comparison(active, items, snapshot, details, directory)} if compare else {}
    return items, {
        **extra,
        'as_of_tokyo':day,'catalogue_generated_at':catalogue['generated_at'],'snapshot_at':snapshot['snapshot_at'],
        'japan_active_before_dedup_and_events':len(live),'japan_active_rankable':len(active),
        'related_events_excluded':sum(bool(row.get('related_event')) for row in live),
        'national_duplicate_rows_excluded':sum(row.get('duplicate_group',row['id'])!=row['id'] for row in live),
        'unmatched_venue_keys':len(unmatched),'unmatched_records':sum(map(len,unmatched.values())),
        'similar_pairs_at_least_0_9':len(similar), 'similar_pairs':similar,
        'containing_pairs_at_least_3':len(contained), 'containing_pairs':contained,
        'venue_counts':dict(Counter(v['tier'] for v in register.venues)),
        'artist_audit_seed': ARTIST_AUDIT_SEED, 'artist_audit_sample': sample,
        **counters
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(ZoneInfo('Asia/Tokyo')).date())
    parser.add_argument('--output',type=Path,default=ROOT/'reports')
    parser.add_argument('--compare', action='store_true', help='Also replay automatic facts and trial weights')
    args = parser.parse_args()
    _, summary = reports(args.as_of.isoformat(),args.output,compare=args.compare)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
