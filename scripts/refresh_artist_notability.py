#!/usr/bin/env python3
"""Refresh the Wikidata cache used by offline exhibition scoring."""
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
from backend.exhibition_details import read_details
from backend.exhibitions import normalized, read_catalog
from backend.exhibition_signals import ARTISTS, ATTRIBUTION

SPARQL = 'https://query.wikidata.org/sparql'
USER_AGENT = 'CultureDesk/1.0 (https://mujianrest.work/; monthly public Wikidata cache)'
JOBS = ('Q1028181', 'Q483501', 'Q1281618', 'Q33231', 'Q42973', 'Q191633',
        'Q15296811', 'Q3391743', 'Q2385298', 'Q644687', 'Q1674421', 'Q10862983',
        'Q11569986', 'Q1925963', 'Q5322166', 'Q627325', 'Q18074503', 'Q7541856',
        'Q33082999', 'Q18216771', 'Q16947657', 'Q21477194', 'Q21550489', 'Q266569',
        'Q3303330', 'Q2707485', 'Q3400050', 'Q1437754', 'Q2519376', 'Q10774753',
        'Q222344', 'Q1323191', 'Q2865798', 'Q10373653', 'Q1114448', 'Q957729',
        'Q111853588', 'Q715301', 'Q329439', 'Q3658608', 'Q10694573', 'Q1062952',
        'Q22343478', 'Q109517242', 'Q11479517', 'Q1229025', 'Q67200599', 'Q7016454',
        'Q56673616', 'Q16485594', 'Q28933278')
KANJI = re.compile(r'[㐀-鿿々]{3,9}')
KATAKANA = re.compile(r'[ァ-ヺー]{2,}(?:[・＝][ァ-ヺー]{2,}){1,3}')
COMPACT_NAME = re.compile(r'([ァ-ヺー]{3,13}|[ぁ-ゖ]{2,7}[㐀-鿿々]{1,4}|[㐀-鿿々]{2,5}[ぁ-ゖ]{2,6})(?=\s*(?:個展|回顧展|作品展|展|[「《｜]))')
NAME = re.compile(r'[A-Z][A-Za-zÀ-ÿ-]{1,}(?:[ .’-]+[A-Z][A-Za-zÀ-ÿ-]{1,}){1,3}')
QID = re.compile(r'Q[1-9][0-9]*')


def candidate_texts(catalogue, details):
    for row in catalogue['items']:
        if row.get('country') != 'JP':
            continue
        yield row.get('title_original', '')
        for ev in row.get('evidence', []):
            yield ev.get('title', '')
        saved = details['entries'].get(row['id'], {})
        if any(ev.get('official') and ev.get('url') == saved.get('url') for ev in row.get('evidence', [])):
            lines = saved.get('paragraphs', [])
            yield from lines[:3]
            yield from (line for line in lines[3:] if ATTRIBUTION.search(line))


def candidates(texts):
    values = set()
    for text in texts:
        lead = text[:280]
        values.update(KATAKANA.findall(lead))
        values.update(COMPACT_NAME.findall(lead))
        values.update(NAME.findall(lead))
        for match in KANJI.finditer(lead):
            token = match[0]
            values.add(token)
            # 展, 作, etc. are often joined directly to an artist's name.
            for n in (3, 4, 5):
                if n < len(token):
                    values.add(token[:n])
                    values.add(token[-n:])
    return sorted(values)


def request_tsv(query):
    url = SPARQL + '?' + urlencode({'query': query})
    request = Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'text/tab-separated-values'})
    with urlopen(request, timeout=65) as response:
        data = response.read().decode('utf-8')
    lines = data.splitlines()
    if not lines or lines[0] != '?human\t?name\t?links':
        raise ValueError('Unexpected Wikidata response')
    for line in lines[1:]:
        parts = line.split('\t')
        if len(parts) != 3:
            continue
        uri, label, links = parts
        qid = uri.rstrip('>').rsplit('/', 1)[-1]
        match = re.fullmatch(r'("(?:[^"\\]|\\.)*")(?:@(ja|en))?', label)
        if QID.fullmatch(qid) and match and links.isdecimal():
            yield qid, json.loads(match[1]), int(links)


def label_query(values):
    labels = ' '.join(json.dumps(value, ensure_ascii=False) + '@' + ('ja' if not value.isascii() else 'en')
                      for value in values)
    jobs = ' '.join('wd:' + job for job in JOBS)
    return (f'SELECT DISTINCT ?human ?name ?links WHERE {{ VALUES ?name {{ {labels} }} '
            f'?human (rdfs:label|skos:altLabel) ?name; wikibase:sitelinks ?links; wdt:P31 wd:Q5. '
            f'VALUES ?job {{ {jobs} }} ?human wdt:P106 ?job. }}')


def occupation_query(job):
    return ('SELECT ?human ?name ?links WHERE { '
            f'?human wdt:P106 wd:{job}; rdfs:label ?name; wikibase:sitelinks ?links. '
            'FILTER(LANG(?name)="ja") } LIMIT 18000')


def existing_query(qids):
    values = ' '.join('wd:' + qid for qid in qids if QID.fullmatch(qid))
    return (f'SELECT ?human ?name ?links WHERE {{ VALUES ?human {{ {values} }} '
            '?human rdfs:label ?name; wikibase:sitelinks ?links. FILTER(LANG(?name) IN ("ja", "en")) }')


def refresh(path, *, broad=False):
    texts = list(candidate_texts(read_catalog(), read_details()))
    names = candidates(texts)
    wanted = {normalized(name) for name in names}
    corpus = '\n'.join(normalized(txt) for txt in texts)
    archived = json.loads(path.read_text()) if path.exists() else {'artists': []}
    collected = {a['qid']: a for a in archived['artists']}
    qids = sorted(collected)
    query_batches = [existing_query(qids[start:start+100]) for start in range(0,len(qids),100)]
    query_batches.extend(label_query(names[start:start+100]) for start in range(0,len(names),100))
    if broad:
        query_batches[:0] = [occupation_query(job) for job in JOBS]
    errors = []
    fresh = set()
    def download(q):
        try:
            return list(request_tsv(q)), None
        except (OSError, ValueError) as error:
            return [], str(error)
    with ThreadPoolExecutor(max_workers=3) as workers:
        for rows, error in workers.map(download, query_batches):
            if error:
                errors.append(error)
                continue
            for qid, name, count in rows:
                key = normalized(name)
                if len(key) < 3 or (qid not in collected and key not in wanted and key not in corpus):
                    continue
                entry = collected.setdefault(qid, {'qid':qid,'name':name,'aliases':[],'sitelinks':count})
                entry['sitelinks'] = count
                if name != entry['name'] and name not in entry['aliases']:
                    entry['aliases'].append(name)
                fresh.add(qid)
    if not fresh:
        raise RuntimeError(f'Wikidata refresh saved no entities: {errors[:4]}')
    value = {'schema_version':1, 'updated_at':datetime.now(timezone.utc).isoformat(), 'source':SPARQL,
             'attempted_queries':len(query_batches), 'failed_queries':len(errors), 'refreshed_entities':len(fresh),
             'artists':sorted(collected.values(),key=lambda entry:entry['qid'])}
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    tmp.replace(path)
    print(f"{len(fresh)} refreshed artists; {len(errors)}/{len(query_batches)} queries failed", flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ARTISTS)
    parser.add_argument('--broad',action='store_true',help='also search Japanese labels for visual-art occupations')
    args = parser.parse_args()
    refresh(args.output,broad=args.broad)
