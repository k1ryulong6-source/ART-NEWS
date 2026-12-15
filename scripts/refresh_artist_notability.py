#!/usr/bin/env python3
"""Resolve extracted credit names with public Wikidata and save an offline cache."""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.exhibition_artists import VARIANTS, artist_key, display_text, exhibition_artist_candidates, name_candidate
from backend.exhibition_details import read_details
from backend.exhibition_priority import matched_intros, PUBLISHER_ATTRIBUTION
from backend.exhibition_signals import ARTISTS, load_entries
from backend.exhibitions import normalized, read_catalog
from backend.storage import ROOT
from backend.snapshot_files import read_snapshot

SPARQL = 'https://query.wikidata.org/sparql'
USER_AGENT = 'CultureDesk/1.0 (https://mujianrest.work/; monthly public Wikidata cache)'
JOBS = set('''
Q1028181 Q483501 Q1281618 Q33231 Q42973 Q191633 Q15296811 Q3391743
Q2385298 Q644687 Q1674421 Q10862983 Q11569986 Q1925963 Q5322166
Q627325 Q18074503 Q7541856 Q33082999 Q18216771 Q16947657 Q21477194
Q21550489 Q266569 Q3303330 Q2707485 Q3400050 Q1437754 Q2519376
Q10774753 Q222344 Q1323191 Q2865798 Q10373653 Q1114448 Q957729
Q111853588 Q715301 Q329439 Q3658608 Q10694573 Q1062952 Q22343478
Q109517242 Q11479517 Q1229025 Q67200599 Q7016454 Q56673616 Q16485594
Q28933278 Q175151 Q212980 Q189290 Q1650915 Q639669 Q205375 Q3501317
Q1209498 Q15980158 Q3665646 Q169470 Q12362622 Q2854222 Q2526255 Q3282637
'''.split())


def candidate_names(catalogue, details, events=()):
    result = {}
    rows = catalogue['items'] + [row for row in events if row.get('event_type') == 'exhibition' and not row.get('is_demo')]
    for row in rows:
        if row.get('country') != 'JP':
            continue
        official, public = matched_intros([row], details['entries'])
        official.extend(intro for intro in public if any(PUBLISHER_ATTRIBUTION.fullmatch(p.strip())
                                                         for p in intro['paragraphs'][-4:]))
        paragraphs = [display_text(p) for intro in official for p in intro['paragraphs']]
        names, _ = exhibition_artist_candidates(
            [row], paragraphs, [p for intro in public for p in intro['paragraphs']],
        )
        public_text = [display_text(p) for intro in public for p in intro['paragraphs'][:6]]
        for name, strong in names:
            key = artist_key(name)
            display, forms, previously_strong = result.get(key, (name, set(), False))
            result[key] = (display, forms, strong or previously_strong)
            forms.update((name, name.translate(VARIANTS)))
            if not name.isascii():
                forms.add(name.replace(' ', '').translate(VARIANTS))
                credit = re.compile(r'(?<![ァ-ヺー・=])' + re.escape(name) + r'\s*\(([^()/]{3,60}?)\s*(?:[/,]\s*)?\d{4}\s*[-~–—]')
                # A full paired spelling with dates in a dedicated public
                # introduction is also evidence for the same person.
                for paragraph in paragraphs[:6] + public_text[:6]:
                    match = credit.search(paragraph)
                    if match and (alias := name_candidate(match[1].strip())) and alias.isascii():
                        forms.add(alias)
    return result


def request_rows(query):
    url = SPARQL + '?' + urlencode({'query': query})
    request = Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/sparql-results+json'})
    with urlopen(request, timeout=36) as response:
        result = json.load(response)
    return result['results']['bindings']


def lookup_query(entries, archived):
    # Query complete labels and aliases for each extracted candidate.
    values = set()
    for name, supplied, _ in entries:
        forms = set(supplied)
        if (entry := archived.get(artist_key(name))) and entry.get('qid'):
            forms.update(form for form in [entry['name'], *entry.get('aliases', [])]
                         if artist_key(form) == artist_key(name))
        for form in forms:
            values.update((form, lang) for lang in ('ja','en','zh'))
    terms = ' '.join(json.dumps(form, ensure_ascii=False) + '@' + lang for form, lang in sorted(values))
    return ('SELECT ?human ?name ?links (GROUP_CONCAT(DISTINCT STR(?job);separator=" ") AS ?jobs) '
            f'WHERE {{ VALUES ?name {{ {terms} }} '
            '?human (rdfs:label|skos:altLabel) ?name; wikibase:sitelinks ?links; wdt:P31 wd:Q5. '
            'OPTIONAL { ?human wdt:P106 ?job. } } GROUP BY ?human ?name ?links')


def lookup_batch(entries, archived):
    bindings = request_rows(lookup_query(entries, archived))
    indexed = {}
    for item in bindings:
        key = normalized(item['name']['value'])
        qid = item['human']['value'].rsplit('/', 1)[-1]
        jobs = {link.rsplit('/', 1)[-1] for link in item['jobs']['value'].split()} if 'jobs' in item else set()
        indexed.setdefault(key, {})[qid] = (int(item['links']['value']), jobs)
    result = {}
    for name, forms, strong in entries:
        key = artist_key(name)
        previous = archived.get(key, {})
        identities = indexed.get(normalized(name), {})
        if not identities:
            identities = {qid:data for form in forms for qid,data in indexed.get(normalized(form), {}).items()}
        # Within an exact-name collision, retain a previously verified identity
        # or require a single human with a relevant occupation.
        known = previous.get('qid')
        choices = {qid: count for qid, (count, jobs) in identities.items() if jobs & JOBS or qid == known}
        if strong and not choices and len(identities) == 1:
            choices = {qid: data[0] for qid,data in identities.items()}
        if known and known in choices:
            choices = {known: choices[known]}
        if len(choices) == 1:
            qid, count = next(iter(choices.items()))
            result[key] = {'name': name, 'qid': qid, 'sitelinks': count}
        elif not identities:
            if not known and strong:
                result[key] = {'name': name, 'lookup_status': 'no_wikidata'}
        else:
            result[key] = {'name': name, 'lookup_status': 'ambiguous'}
    return result


def refresh(path):
    catalogue, details = read_catalog(), read_details()
    snapshot = read_snapshot(ROOT/'data/live.json')
    candidates = candidate_names(catalogue, details, snapshot['events'])
    archived = {}
    for entry in load_entries(path, 'artists'):
        for name in (entry['name'], *entry.get('aliases', [])):
            key = artist_key(name)
            if key in archived and archived[key].get('qid') != entry.get('qid'):
                archived[key] = {}
            else:
                archived[key] = entry
    for key, entry in archived.items():
        if key in candidates and entry.get('verified_name') and entry.get('credit_url'):
            candidates[key][1].add(entry['verified_name'])
    entries = sorted(candidates.values())
    batches = [entries[i:i+12] for i in range(0, len(entries), 12)]
    errors = []
    fresh = {}
    def download(batch):
        for _ in range(2):
            try:
                return lookup_batch(batch, archived), None
            except (OSError, ValueError, KeyError) as error:
                failure = str(error)
        return {}, failure
    with ThreadPoolExecutor(max_workers=3) as workers:
        for results, error in workers.map(download, batches):
            if error:
                errors.append(error)
            fresh.update(results)
    if not fresh:
        raise RuntimeError(f'Wikidata refresh saved no results: {errors[:4]}')
    if errors:
        print(f'Wikidata query failures: {sorted(set(errors))[:6]}', file=sys.stderr, flush=True)
    entries = []
    for key, (name, _, strong) in sorted(candidates.items()):
        entry = fresh.get(key) or archived.get(key)
        if entry and entry.get('qid'):
            record = {'name': name, 'qid': entry['qid'], 'sitelinks': entry['sitelinks']}
            previous = archived.get(key, {})
            if previous.get('qid') == entry['qid'] and previous.get('credit_url'):
                record.update(verified_name=previous['verified_name'], credit_url=previous['credit_url'])
            if previous.get('qid') == entry['qid'] and previous.get('life_years'):
                record['life_years'] = previous['life_years']
            entries.append(record)
        elif entry and (entry.get('lookup_status') == 'ambiguous' or strong and entry.get('lookup_status') == 'no_wikidata'):
            entries.append({'name': name, 'lookup_status': entry['lookup_status']})
    value = {'schema_version':2, 'updated_at':datetime.now(timezone.utc).isoformat(), 'source':SPARQL,
             'candidate_names':len(candidates), 'attempted_queries':len(batches), 'failed_queries':len(errors),
             'artists':entries}
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    tmp.replace(path)
    print(f"{len(fresh)} current results for {len(candidates)} candidates; {len(errors)}/{len(batches)} queries failed", flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ARTISTS)
    args = parser.parse_args()
    refresh(args.output)
