#!/usr/bin/env python3
"""Recompute the offline exhibition acceptance report for a Tokyo date."""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.exhibition_assets import public_items
from backend.exhibition_details import read_details
from backend.exhibition_priority import collection
from backend.exhibition_signals import VENUES, VenueRegister, load_entries
from backend.exhibitions import read_catalog
from backend.snapshot_files import read_snapshot
from backend.storage import ROOT

FIELDS = ['id','展名','场馆','tier','V','P','A','M','总分','是否暂估','报道数']
STATUS = {'cancelled','postponed','needs_confirmation','tentative'}


def reports(day, directory):
    catalogue = read_catalog()
    snapshot = read_snapshot(ROOT/'data/live.json')
    items = public_items(catalogue,snapshot['events'],details=read_details(),news=snapshot['content'],
                         sources=snapshot['sources'])
    register = VenueRegister(load_entries(VENUES,'venues'))
    unmatched = defaultdict(list)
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
    counters = Counter()
    with (directory/'exhibition-scores.csv').open('w',encoding='utf-8',newline='') as stream:
        writer = csv.writer(stream,lineterminator='\n')
        writer.writerow(FIELDS)
        for row in active:
            rec=row['recommendation']
            v,p,a,m=[x['points'] for x in rec['importance_assessment']]
            writer.writerow([row['id'],row['title_original'],row.get('venue'),rec['venue_tier'],v,p,a,m,
                             rec['importance_score'],'是' if rec['provisional'] else '否',len(rec['reports'])])
            counters[rec['group']] += 1
            counters['artist_auto'] += a > 0
            counters['report_auto'] += m > 0
            counters['exactly_35'] += rec['importance_score'] == 35
            counters['worth_collection'] += rec['group']=='worth' and collection(row)
    return items, {
        'as_of_tokyo':day,'catalogue_generated_at':catalogue['generated_at'],'snapshot_at':snapshot['snapshot_at'],
        'japan_active_before_dedup_and_events':len(live),'japan_active_rankable':len(active),
        'related_events_excluded':sum(bool(row.get('related_event')) for row in live),
        'national_duplicate_rows_excluded':sum(row.get('duplicate_group',row['id'])!=row['id'] for row in live),
        'unmatched_venue_keys':len(unmatched),'unmatched_records':sum(map(len,unmatched.values())),
        **counters
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(ZoneInfo('Asia/Tokyo')).date())
    parser.add_argument('--output',type=Path,default=ROOT/'reports')
    args = parser.parse_args()
    _, summary = reports(args.as_of.isoformat(),args.output)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
