"""Source-checked names and artwork for film works, independent of their showtimes."""
import json
import re
import time
import unicodedata
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import chain
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .film_calendar import DATA, calendar_event_allowed, film_image as image_url, read_calendar, text as node_text
from .film_profiles import article_profiles, eiga_profile, prose
from .snapshot_files import encoded, replace_file

METADATA = DATA.with_name('film-metadata.json')
DOUBAN = 'https://m.douban.com'
WIKIDATA = 'https://www.wikidata.org/w/api.php'
TMDB = 'https://www.themoviedb.org'
APPLE = 'https://www.apple.com/tv-pr/originals.originals.json'
VERA = 'https://www.cinemavera.com/preview.html'
VERA_CURRENT = 'https://www.cinemavera.com/programs.html'
MOVIE_TYPES = {'cinema_release', 'cinema_screening', 'festival_screening', 'streaming_release'}
SERIES_FORMATS = {'series', 'animated_series'}
ART_FIELDS = ('poster_url', 'poster_source_url', 'artwork_url', 'artwork_source_url', 'artwork_kind')
TITLE_FIELDS = ('title_zh', 'douban_id', 'douban_url', 'match_source_url')
TV_TYPES = {'Q5398426', 'Q1259759', 'Q581714', 'Q3464665'}
VERSION = re.compile(r'(?:\s|[［【(])(?:[248]K|DCP|35mm|リストア版|デジタル復元|デジタルリマスター|修復版|上映版|〈.*再上映〉).*$', re.I)
PROGRAMME = re.compile(r'^\s*(?:[2-9２-９]本(?:立て|セット)|オールナイト|短編(?:特集|プログラム)|上映プログラム|.*(?:lineup|short films program(?:me)?|double feature)$)', re.I)
YEAR = r'(?:18|19|20)\d{2}'


def clean(value):
    return ' '.join((value or '').split())


def name_key(text):
    folded = unicodedata.normalize('NFKC', str(text or '')).casefold()
    return ''.join(char for char in unicodedata.normalize('NFKD', folded) if char.isalnum())


def work_title(title):
    return VERSION.sub('', clean(title)).strip(' 『』〈〉「」')


def is_programme(row):
    return bool(row.get('program') or PROGRAMME.search(row.get('title_original') or ''))


def film_key(row, *, include_programmes=False):
    if (row.get('event_type') not in MOVIE_TYPES or row.get('is_demo') or row.get('evidence_status') == 'unverified'
            or (not include_programmes and is_programme(row))):
        return None
    title = name_key(work_title(row.get('title_original')))
    proof = row.get('programme_url') or row.get('evidence_url')
    if not title or not proof:
        return None
    # An undifferentiated theatre schedule can screen two films with the same title in different programmes.
    edition = row.get('streaming_season', '') if row.get('streaming_format') in SERIES_FORMATS else ''
    if row.get('source_id') == 'cinema-vera':
        edition = row['start_date']
    return sha256(encoded([title, proof, edition])).hexdigest()[:24]


def title_work(row):
    """Use a catalogued work ID, never a venue, programme page or title alone."""
    if is_programme(row):
        return None
    proof = urlsplit(row.get('programme_url') or row.get('evidence_url') or '')
    if proof.hostname == 'eiga.com' and (movie := re.fullmatch(r'/movie/(\d+)/?', proof.path)):
        return 'eiga:' + movie[1]
    netflix = str(row.get('netflix_title_id') or '')
    if netflix.isdecimal():
        if row.get('streaming_format') in SERIES_FORMATS:
            if season := row.get('streaming_season'):
                return f'netflix:{netflix}:season:{season}'
            return None
        return 'netflix:' + netflix
    return None


def verified_titles(works, records):
    shared = defaultdict(dict)
    for work, record in chain(
        ((record.get('title_work'), record) for record in records.values()),
        ((title_work(row), records.get(key, {})) for key, row in works),
    ):
        if work and record.get('title_zh') and str(record.get('douban_id', '')).isdecimal():
            subject = record['douban_id']
            saved = shared[work].get(subject, {})
            if record.get('title_checked_at', '') >= saved.get('title_checked_at', ''):
                shared[work][subject] = record
    return {work: next(iter(candidates.values())) for work, candidates in shared.items() if len(candidates) == 1}


def with_verified_title(row, record, shared):
    match = shared.get(title_work(row), {})
    if match and not record.get('title_zh') and record.get('douban_id') in (None, match['douban_id']):
        return {**record, **{field: match[field] for field in TITLE_FIELDS if field in match}}
    return record


def read_metadata(path=METADATA):
    if not path.exists():
        return {'schema_version': 1, 'records': {}}
    payload = json.loads(path.read_bytes())
    if payload.get('schema_version') != 1 or not isinstance(payload.get('records'), dict):
        raise ValueError('invalid_film_metadata')
    return payload


def write_metadata(payload, path=METADATA):
    replace_file(path, encoded(payload))


def calendar_with_films(events=(), *, articles=(), links=(), calendar=None, metadata=None):
    calendar = read_calendar() if calendar is None else calendar
    metadata = read_metadata() if metadata is None else metadata
    event_urls = {row['id']: row['evidence_url'] for row in events if row.get('evidence_url') and film_key(row)}
    evidence = defaultdict(set)
    for link in links:
        if url := event_urls.get(link['event_id']):
            evidence[link['content_id']].add(url)
    archived = article_profiles(articles, evidence)
    works, published = [], {}
    items = [row for row in calendar['items'] if calendar_event_allowed(row)]
    for row in [*items, *calendar.get('now_showing', []), *events]:
        if not calendar_event_allowed(row):
            continue
        if key := film_key(row, include_programmes=True):
            works.append((key, row))
            if profile := row.get('profile'):
                if len(profile.get('text', '')) > len(published.get(key, {}).get('text', '')):
                    published[key] = profile
    films, profiles = {}, {}
    shared = verified_titles(works, metadata['records'])
    for key, row in works:
        record = with_verified_title(row, metadata['records'].get(key, {}), shared)
        if key not in profiles:
            url = row.get('programme_url') or row.get('evidence_url')
            saved = record.get('profile', {})
            profile = {**published.get(key, {}), **saved, **archived.get(url, {})}
            if saved.get('language') in ('zh', 'zh-CN'):
                profile.update(saved)
            if profile:
                profiles[key] = profile
        details = {field: record[field] for field in (
            *TITLE_FIELDS, 'original_title', 'year', *ART_FIELDS
        ) if record.get(field)}
        if key in profiles:
            details['profile_id'] = key
        if details:
            films[row['id']] = details
    return {**calendar, 'items': items, 'films': films, 'profiles': profiles, 'film_metadata_report': metadata.get('report')}


def artwork_fields(image, page, kind):
    raw = image.get('data-src') or image.get('src') if image else None
    if raw and (url := image_url(raw, page)):
        return {'artwork_url': url, 'artwork_source_url': page, 'artwork_kind': kind}
    return {}


def bungeiza_artwork(row, soup, page, expected):
    anchor = urlsplit(page).fragment
    programme = soup.find(id=anchor)
    schedule = programme.find_next_sibling('div', class_='schedule-content') if programme else None
    if not schedule:
        return {}, None, ''
    images = programme.select('.schedule-box-img img[src$=".jpg"], .schedule-box-img img[src$=".png"]')
    if not images:
        images = programme.select('img[src$="-p.jpg"], img[src$="-p.png"]')
    if is_programme(row):
        announced = [programme.find('h1'), *schedule.select('.schedule-program > p')]
        if any(name_key(work_title(node_text(name))) == expected for name in announced):
            return artwork_fields(next(iter(images), None), page, 'programme'), None, ''
        return {}, None, ''

    # The venue can place several film titles and their credits inside one paragraph.
    credits = []
    for paragraph in schedule.select('p.nihon-date'):
        heading = []
        for child in paragraph.children:
            if child.name == 'small':
                title = name_key(work_title(' '.join(heading)))
                if title:
                    credits.append((title, node_text(child)))
                heading.clear()
            elif child.name == 'br':
                heading.clear()
            else:
                heading.append(str(child) if child.name is None else node_text(child))
    matching = [(index, description) for index, (title, description) in enumerate(credits, 1) if title == expected]
    if len(matching) != 1:
        return {}, None, ''
    index, details = matching[0]
    stem = f'/photo/{anchor.removeprefix("d")}-{index:02}-'
    if len(credits) == 1:
        poster = next((img for img in images if img['src'].endswith(('-p.jpg', '-p.png'))), None)
    else:
        poster = next((img for img in images if img['src'] in (stem+'p.jpg', stem+'p.png')), None)
    still = next((img for img in schedule.select('.schedule-content-img img[src]')
                  if img['src'] in (stem+'s1.jpg', stem+'s1.png')), None)
    fallback = artwork_fields(still, page, 'still')
    if not fallback and not poster and len(images) == 1:
        fallback = artwork_fields(images[0], page, 'programme')
    return fallback, poster, details


def page_movie(row, soup, page):
    """Read the identified film or programme's artwork, credits and introduction."""
    host = urlsplit(page).hostname
    expected = name_key(work_title(row.get('title_original')))
    info, poster, details = {}, None, ''
    if host == 'eiga.com':
        details = node_text(soup.select_one('p.data'))
        if expected and name_key(work_title(node_text(soup.find('h1')))) == expected:
            if profile := eiga_profile(soup, page):
                info['profile'] = profile
        poster = soup.select_one('.poster-img img, div.pict-area img, img[itemprop=image], .movie-poster img')
        hero = soup.select_one('.hero-img img')
        if hero and name_key(hero.get('alt')) == expected:
            info.update(artwork_fields(hero, page, 'still'))
        if not poster:
            for block in soup.select('script[type="application/ld+json"]'):
                try:
                    data = json.loads(block.string or '')
                except ValueError:
                    continue
                for movie in data if isinstance(data, list) else [data]:
                    if movie.get('@type') == 'Movie' and name_key(movie.get('name')) == expected:
                        image = movie.get('image')
                        info['poster_url'] = image_url(image.get('url') if isinstance(image, dict) else image, page)
    elif host == 'www.apple.com' and urlsplit(page).path.startswith('/tv-pr/originals/'):
        if name_key(node_text(soup.select_one('h1.description-title'))) == expected:
            if profile := prose(node_text(soup.select_one('.description-copy')), 'en', page):
                info['profile'] = profile
    elif host == 'www.imageforum.co.jp':
        details = ' '.join(map(node_text, soup.select('p.text, .movie-data, .movieDetail')))[:7000]
        poster = soup.select_one('img.wp-post-image')
        heading = node_text(soup.select_one('h2.schedule-day-title3'))
        if name_key(work_title(heading)) == expected:
            if profile := prose(node_text(soup.select_one('.movie-right p.text')), 'ja', page):
                info['profile'] = profile
    elif host == 'www.eurospace.co.jp':
        details = node_text(soup.select_one('p.work-caption'))
        poster = soup.select_one('img[src*="_chirashi."]')
        info.update(artwork_fields(soup.select_one('img[src*="_bamensha."]'), page, 'still'))
        if any(name_key(work_title(node_text(heading))) == expected for heading in soup.select('h2')):
            if profile := prose(node_text(soup.select_one('p.work-text')), 'ja', page):
                info['profile'] = profile
    elif host == 'www.shin-bungeiza.com':
        info, poster, details = bungeiza_artwork(row, soup, page, expected)
    elif host == 'www.cinemavera.com':
        period = re.findall(r'\d{4}/\d{2}/\d{2}', node_text(soup.select_one('ul.subject .schedule')))
        dates = [value.replace('/', '-') for value in period]
        if len(dates) != 2 or not dates[0] <= row['start_date'] <= dates[1]:
            return info
        films = []
        for block in soup.select('ul.films[id]'):
            heading = node_text(block.select_one('h3')).strip('『』')
            label = re.sub(r'\s*[（(]\d+分[^)）]*[)）]\s*$', '', heading)
            if name_key(work_title(label)) == expected:
                films.append(block)
        if len(films) != 1:
            return info
        description = films[0].select_one('li.txt')
        details = node_text(description)
        page += '#' + films[0]['id']
        if description:
            story = ' '.join(part for part in description.stripped_strings
                             if not re.match(r'^(?:公開|監督|出演)\s*[：:]|^[©Ⓒ]', part))
            if profile := prose(story, 'ja', page):
                info['profile'] = profile
        info.update(artwork_fields(films[0].select_one('li.img img[src*="/files/"]'), page, 'still'))
        info['programme_start'], info['programme_end'] = dates
    elif host == 'diaphana.fr':
        poster = soup.select_one('img[src*="affiche"], img[class*="affiche"]')
        details = node_text(soup.select_one('.film-infos, .film-details'))
    elif host in ('whatson.bfi.org.uk', 'www.bfi.org.uk'):
        heading = node_text(soup.find('h1'))
        if name_key(work_title(heading)) != expected:
            return info
        poster = soup.select_one('img[src*="poster"], img[alt*="poster" i]')
        details = node_text(soup.select_one('.film-details, .event-details'))
    if poster:
        info['poster_url'] = image_url(poster.get('data-src') or poster.get('src'), page)
    if info.get('poster_url'):
        info['poster_source_url'] = page
    details = unicodedata.normalize('NFKC', details)
    original = re.search(r'(?:原題(?:または英題)?|Original title)\s*:\s*([^/|©()]{2,115}?)(?=\s*(?:日本語|字幕|劇場公開日|製作|配給|配信|[/|©()]|$))',
                         details, flags=re.I)
    year = re.search(rf'({YEAR})\s*年(?:製作|作品|公開)|(?:^|[（(])\s*({YEAR})[年・/／)]|公開[：:]\s*({YEAR})年', details)
    if host == 'www.eurospace.co.jp':
        year = re.search(rf'\b({YEAR})年?\s*/', details)
    if original:
        info['original_title'] = clean(original[1])
    if year:
        info['year'] = int(next(value for value in year.groups() if value))
    if info.get('year') or info.get('original_title'):
        info['identity_source_url'] = page
    return info


def parse_douban_results(page):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page.decode('utf-8', errors='replace'), 'html.parser')
    result = {}
    for link in soup.select('a[href^="/movie/subject/"]'):
        match = re.fullmatch(r'/movie/subject/(\d+)/?', link['href'])
        title = node_text(link.select_one('.subject-title'))
        if match and title:
            result[match[1]] = title
    return result if result or re.match(r'^豆瓣\s*[:：]', node_text(soup.title)) else None


def title_language(title):
    if re.search(r'[\u3040-\u30ff\u3400-\u9fff]', title):
        return 'ja'
    if re.search(r'[\u0400-\u04ff]', title):
        return 'ru'
    if re.search(r'[\uac00-\ud7af]', title):
        return 'ko'
    return 'en'


def claim_values(entity, key):
    return [claim['mainsnak']['datavalue']['value'] for claim in entity.get('claims', {}).get(key, [])
            if claim.get('rank') != 'deprecated' and claim.get('mainsnak', {}).get('datavalue')]


def chinese_title(title):
    return re.search(r'[\u3400-\u9fff]', title) and not re.search(r'[\u3040-\u30ff\uac00-\ud7af]', title)


def parse_douban_awards(page, year):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page, 'html.parser', from_encoding='utf-8')
    if not re.fullmatch(rf'第\d+届.+[（(]{year}[）)]的获奖名单', node_text(soup.h1)):
        return []
    entries = set()
    for link in soup.select('.r_main a[href]'):
        subject = re.fullmatch(r'https://movie\.douban\.com/subject/(\d+)/', link['href'])
        label = re.sub(r'[\u200b-\u200f\ufeff]', '', node_text(link)).strip()
        if subject and label:
            entries.add((subject[1], label))
    return sorted(entries)


def douban_title(subject, title, source_url):
    return {'douban_id': subject, 'douban_url': f'https://movie.douban.com/subject/{subject}/',
            'title_zh': title, 'match_source_url': source_url}


def douban_statement_title(entity, subject, names):
    """Read the optional source title attached to the Douban ID itself."""
    titles = set()
    for claim in entity.get('claims', {}).get('P4529', []):
        if claim.get('rank') == 'deprecated' or claim.get('mainsnak', {}).get('datavalue', {}).get('value') != subject:
            continue
        for snak in claim.get('qualifiers', {}).get('P1810', []):
            value = snak.get('datavalue', {}).get('value')
            if not isinstance(value, str):
                continue
            title = re.sub(rf'\s*[（(]{YEAR}[）)]\s*$', '', clean(value))
            for name in sorted(names, key=len, reverse=True):
                if title.casefold().endswith(' ' + name.casefold()):
                    title = title[:-len(name)].strip()
                    break
            if chinese_title(title):
                titles.add(title)
    return next(iter(titles)) if len(titles) == 1 else None


def wikidata_matches(entities, title, year=None, *, exact_ids=(), series=False, netflix_id=None, season=0):
    matches = []
    for identifier, entity in entities.items():
        labels = [entry['value'] for entry in entity.get('labels', {}).values()]
        aliases = [entry['value'] for entries in entity.get('aliases', {}).values() for entry in entries]
        if identifier not in exact_ids and name_key(title) not in {name_key(name) for name in labels + aliases}:
            continue
        kinds = {value.get('id') for value in claim_values(entity, 'P31') if isinstance(value, dict)}
        netflix_ids = {str(value) for value in claim_values(entity, 'P1874')}
        same_netflix_work = netflix_id is not None and str(netflix_id) in netflix_ids
        if series and (not same_netflix_work or not kinds & TV_TYPES):
            continue
        if series and season > 1 and 'Q3464665' not in kinds:
            continue
        if not series and (kinds & TV_TYPES or netflix_id and netflix_ids and not same_netflix_work):
            continue
        years = [int(value['time'][1:5]) for value in claim_values(entity, 'P577')
                 if isinstance(value, dict) and re.match(r'^\+\d{4}-', value.get('time', ''))]
        released = min(years, default=None)
        if not same_netflix_work and (not released or year and abs(released - year) > 1):
            continue
        ids = claim_values(entity, 'P4529')
        posters = claim_values(entity, 'P4947')
        if ids or posters:
            subject = str(ids[0]) if len(set(ids)) == 1 else None
            matches.append({'id': subject,
                            'douban_title': douban_statement_title(entity, subject, labels + aliases) if subject else None,
                            'tmdb': str(posters[0]) if len(set(posters)) == 1 else None,
                            'lookup_names': list(dict.fromkeys(entity['labels'][language]['value']
                                                 for language in ('en', 'mul', 'zh-hans', 'zh') if language in entity.get('labels', {}))),
                            'year': released, 'source': 'https://www.wikidata.org/wiki/' + identifier,
                            'same_netflix_work': same_netflix_work})
    if any(match['same_netflix_work'] for match in matches):
        matches = [match for match in matches if match['same_netflix_work']]
    if year and len(matches) > 1:
        matches = [match for match in matches if match['year'] == year]
    return matches[0] if len(matches) == 1 else {}


class MovieLookup:
    def __init__(self, fetch_factory=None):
        from .exhibition_sources import PublicHost
        self.fetch_factory = fetch_factory or PublicHost
        self.hosts = {}
        self.cache = {}
        self.errors = defaultdict(int)
        self.error_reasons = {}
        self.wikidata_last = 0
        self.wikidata_unavailable = False
        self.locks = {}
        self.award_index = defaultdict(dict)

    def get(self, url):
        url = urlunsplit(urlsplit(url)._replace(fragment=''))
        hostname = urlsplit(url).hostname
        with self.locks.setdefault(hostname, Lock()):
            if url not in self.cache:
                try:
                    if hostname not in self.hosts:
                        self.hosts[hostname] = self.fetch_factory(url)
                    elif getattr(self.hosts[hostname], 'blocked', None):
                        return b''
                    self.cache[url] = self.hosts[hostname](url)
                except (OSError, ValueError) as exc:
                    from .exhibition_sources import error_kind
                    self.errors[hostname] += 1
                    self.error_reasons.setdefault(hostname, error_kind(exc))
                    self.cache[url] = b''
            return self.cache[url]

    def wikidata(self, title, year, *, series=False, netflix_id=None, season=0):
        def request_unlocked(**params):
            url = WIKIDATA + '?' + urlencode({'format': 'json', 'maxlag': 5, **params})
            if self.wikidata_unavailable:
                return {}
            if url in self.cache:
                return self.cache[url]
            # Use Wikimedia's documented machine API with a named client and sequential requests.
            time.sleep(max(0, .75 - (time.monotonic() - self.wikidata_last)))
            self.wikidata_last = time.monotonic()
            try:
                with urlopen(Request(url, headers={'User-Agent': 'CultureDesk/0.4 FilmCalendar (+https://mujianrest.work/)',
                                                   'Accept': 'application/json'}), timeout=9) as response:
                    if response.url != url:
                        return {}
                    result = json.loads(response.read(3_000_000))
                if result.get('error', {}).get('code') in ('maxlag', 'ratelimited'):
                    self.wikidata_unavailable = True
                self.cache[url] = result
            except (OSError, ValueError) as exc:
                if isinstance(exc, HTTPError) and exc.code in (403, 429):
                    self.wikidata_unavailable = True
                self.errors['www.wikidata.org'] += 1
                self.cache[url] = {}
            return self.cache[url]
        def request(**params):
            with self.locks.setdefault('www.wikidata.org', Lock()):
                return request_unlocked(**params)
        found = request(action='wbsearchentities', search=title, language=title_language(title), type='item', limit=7)
        ids = [row['id'] for row in found.get('search', [])
               if re.fullmatch(r'Q\d+', row['id']) and name_key(row.get('match', {}).get('text')) == name_key(title)]
        if not ids:
            return {}
        result = request(action='wbgetentities', ids='|'.join(ids), props='labels|aliases|claims',
                         languages='mul|en|ja|zh|zh-hans|fr|en-gb|es|it|ko|de|ru')
        return wikidata_matches(result.get('entities', {}), title, year, exact_ids=set(ids),
                                series=series, netflix_id=netflix_id, season=season)

    def douban(self, title):
        url = DOUBAN + '/search?' + urlencode({'type': '1002', 'query': title})
        page = self.get(url)
        matches = parse_douban_results(page) if page else None
        if matches is not None:
            return matches, url
        if page:
            self.error_reasons.setdefault(urlsplit(DOUBAN).hostname, 'unexpected_search_page')
        return {}, None

    def load_awards(self, sources, cached, instant):
        refresh_after = (instant - timedelta(days=7)).isoformat()
        deadline = time.monotonic() + 35
        saved = {}
        refreshed = 0
        for source in sources:
            url, year = source['url'], source['year']
            if not re.fullmatch(r'https://movie\.douban\.com/awards/[a-z0-9-]+/\d+/nominees', url):
                continue
            previous = cached.get(url, {})
            if previous.get('year') == year and previous.get('entries'):
                saved[url] = previous
            if time.monotonic() >= deadline or saved.get(url, {}).get('checked_at', '') > refresh_after:
                continue
            if (payload := self.get(url)) and (entries := parse_douban_awards(payload, year)):
                saved[url] = {'year': year, 'checked_at': instant.isoformat(), 'entries': entries}
                refreshed += 1
        self.award_index.clear()
        for url, record in saved.items():
            for subject, label in record['entries']:
                for space in re.finditer(r'\s+', label):
                    title, original = label[:space.start()], label[space.end():]
                    original_key = name_key(original)
                    if len(original_key) >= 8 and len(original.split()) > 1 and chinese_title(title):
                        self.award_index[record['year'], original_key][subject, title] = url
        return saved, refreshed

    def award_title(self, row, facts):
        if not facts.get('identity_source_url') or is_programme(row) or row.get('streaming_format') in SERIES_FORMATS:
            return {}
        original = work_title(facts.get('original_title') or row.get('title_original'))
        matches = self.award_index.get((facts.get('year'), name_key(original)), {})
        if len(matches) == 1:
            (subject, title), source_url = next(iter(matches.items()))
            if facts.get('douban_id') in (None, subject):
                return douban_title(subject, title, source_url)
        return {}

    def source_facts(self, row):
        from bs4 import BeautifulSoup
        from .reading import public_url
        page = public_url(row.get('programme_url') or row.get('evidence_url'))
        if not page:
            return {}
        source = row.get('source_id')
        if source == 'apple-tv':
            try:
                items = json.loads(self.get(APPLE))['results']['originals']
            except (ValueError, KeyError, TypeError):
                return {}
            item = next((item for item in items if item.get('showTypeKey') == 'films'
                         and name_key(item.get('title')) == name_key(row['title_original'])), None)
            if item:
                art = item.get('image') or {}
                poster = public_url((art.get('dirpath') or '') + (art.get('name') or ''), APPLE) if art.get('name') else None
                return {**page_movie(row, BeautifulSoup(self.get(page), 'html.parser'), page),
                        'poster_url': poster, 'poster_source_url': page, 'year': int(row['start_date'][:4]),
                        'identity_source_url': page}
            return {}
        if source == 'cinema-vera':
            for programme in (VERA_CURRENT, VERA):
                found = page_movie(row, BeautifulSoup(self.get(programme), 'html.parser'), programme)
                if found:
                    return found
            return {}
        if source == 'disney-hulu' and urlsplit(page).hostname == 'press.disneyplus.com':
            soup = BeautifulSoup(self.get(page), 'html.parser')
            years = set()
            for node in soup.select('.rich-text-container > p'):
                item = re.fullmatch(rf'(?:Disney\+|Hulu|Disney\+ and Hulu): (.+?)\s+\(({YEAR})\)', node_text(node))
                if item and name_key(item[1]) == name_key(row['title_original']):
                    years.add(int(item[2]))
            return {'year': next(iter(years)), 'identity_source_url': page} if len(years) == 1 else {}
        if urlsplit(page).hostname not in ('eiga.com', 'www.eurospace.co.jp', 'www.imageforum.co.jp',
                                         'www.shin-bungeiza.com', 'www.cinemavera.com',
                                         'diaphana.fr', 'whatson.bfi.org.uk', 'www.bfi.org.uk'):
            return {}
        return page_movie(row, BeautifulSoup(self.get(page), 'html.parser'), page)

    def resolve(self, row, *, previous=None, verify_title=True, refresh_details=True):
        previous = previous or {}
        published = {key: row[key] for key in ART_FIELDS if row.get(key)}
        facts = {}
        if previous.get('identity_source_url'):
            facts = {field: previous[field] for field in ('original_title', 'year', 'identity_source_url')
                     if previous.get(field)}
        if refresh_details or not facts.get('year'):
            facts.update({key: value for key, value in self.source_facts(row).items() if value})
        facts.update(published)
        if is_programme(row):
            return facts
        title = facts.get('original_title') or row.get('premiere_title') or work_title(row['title_original'])
        year = facts.get('year') or row.get('film_year')
        series = row.get('streaming_format') in SERIES_FORMATS
        netflix_id = row.get('netflix_title_id')
        season = row.get('streaming_season') or 0
        if row.get('event_type') == 'streaming_release' and not series and not year:
            year = int(row['start_date'][:4])
        # Work listings can join their original title and English title into a single string.
        bilingual = re.fullmatch(r'(.+?[\u3040-\u30ff\u3400-\u9fff])\s+([A-Za-z][\x20-\x7e’]+)', title)
        names = list(reversed(bilingual.groups())) + [title] if bilingual else [title]
        if series and season > 1:
            names = [f'{name} Season {season}' for name in names]
        from_awards = self.award_title(row, {**facts, 'douban_id': previous.get('douban_id')}) if verify_title else {}
        cross_reference = {}
        if (verify_title and not from_awards) or not (facts.get('poster_url') or previous.get('poster_url') or series):
            for name in names[:2]:
                cross_reference = (self.wikidata(name, year, series=series, netflix_id=netflix_id, season=season)
                                   if series or netflix_id else self.wikidata(name, year))
                if cross_reference:
                    break
        if verify_title:
            facts.update(from_awards or self.match_title(names, year, cross_reference, series=series,
                                                        original_confirmed=bool(facts.get('original_title'))))
        if not series and not (facts.get('poster_url') or previous.get('poster_url')) and (tmdb := cross_reference.get('tmdb')) and tmdb.isdecimal():
            from bs4 import BeautifulSoup
            from .reading import public_url
            page = f'{TMDB}/movie/{tmdb}'
            soup = BeautifulSoup(self.get(page), 'html.parser')
            poster = soup.select_one('meta[property="og:image"][content*="/w500/"]')
            if poster and (url := public_url(poster['content'])) and urlsplit(url).hostname == 'media.themoviedb.org':
                facts.update(poster_url=url, poster_source_url=page)
        if cross_reference:
            facts['wikidata_url'] = cross_reference['source']
            if cross_reference.get('year'):
                facts['year'] = facts.get('year') or cross_reference['year']
        if facts.get('original_title') and not facts.get('identity_source_url'):
            facts.pop('original_title')
        return facts

    def match_title(self, names, year, reference, *, series=False, original_confirmed=False):
        subject = reference.get('id')
        if series and not subject:
            return {'title_lookup_failed': True} if self.wikidata_unavailable else {}
        if subject and (title := reference.get('douban_title')):
            return douban_title(subject, title, reference['source'] + '#P4529')
        known_year = reference.get('year') or year
        matching_year = bool(reference.get('tmdb') and (not year or reference.get('year') == year))
        verified_link = {}
        for name in list({name_key(name): name for name in [*names, *reference.get('lookup_names', [])]}.values())[:4]:
            candidate = subject
            results, source_url = self.douban(name)
            if not source_url:
                return {'title_lookup_failed': True}
            if candidate and candidate not in results and known_year:
                results, source_url = self.douban(f'{name} {known_year}')
                if not source_url:
                    return {'title_lookup_failed': True}
            unique_original = original_confirmed and len(name_key(name)) >= 12 and len(results) == 1
            if not candidate and results and known_year and (matching_year or unique_original):
                dated, dated_url = self.douban(f'{name} {known_year}')
                if not dated_url:
                    return {'title_lookup_failed': True}
                if len(dated) == 1 and next(iter(dated)) in results:
                    candidate, results, source_url = next(iter(dated)), dated, dated_url
            if translated := results.get(candidate):
                match = {'douban_id': candidate, 'douban_url': f'https://movie.douban.com/subject/{candidate}/',
                         'match_source_url': source_url}
                if chinese_title(translated):
                    match['title_zh'] = translated
                    return match
                if subject:
                    verified_link = match
        return verified_link


def refresh_metadata(calendar, events, previous, *, instant=None, limit=80, seconds=300, lookup=None, award_sources=()):
    lookup = lookup or MovieLookup()
    instant = instant or datetime.now(timezone.utc)
    today = instant.astimezone(ZoneInfo('Asia/Tokyo')).date().isoformat()
    retry_title_after = (instant - timedelta(days=1)).isoformat()
    retry_art_after = (instant - timedelta(days=7)).isoformat()
    deadline = time.monotonic() + seconds
    records = dict(previous['records'])
    groups = defaultdict(list)
    vera_titles = defaultdict(list)
    for row in chain(calendar['items'], calendar.get('now_showing', []), events):
        if not calendar_event_allowed(row):
            continue
        if identifier := film_key(row, include_programmes=True):
            groups[identifier].append(row)
            if row.get('source_id') == 'cinema-vera':
                vera_titles[name_key(work_title(row['title_original']))].append((identifier, row['start_date']))
    works = [(identifier, row) for identifier, rows in groups.items() for row in rows]
    shared = verified_titles(works, records)
    awards, refreshed_awards = lookup.load_awards(award_sources, previous.get('douban_awards', {}), instant)
    award_matches = set()
    now = instant.isoformat()
    if awards:
        for identifier, rows in groups.items():
            row = rows[0]
            work = title_work(row)
            prior = with_verified_title(row, records.get(identifier, {}), shared)
            if not prior.get('title_zh') and (match := lookup.award_title(row, prior)):
                records[identifier] = {**prior, **match, 'source_title': row['title_original'], 'title_checked_at': now}
                if work:
                    records[identifier]['title_work'] = work
                award_matches.add(work or identifier)
        shared = verified_titles(works, records)
    title_checks = {}
    title_attempts_at = {}
    for record in records.values():
        if work := record.get('title_work'):
            checked = record.get('title_checked_at', '')
            title_checks[work] = max(checked, title_checks.get(work, ''))
            attempted = record.get('title_attempted_at', '')
            title_attempts_at[work] = max(attempted, title_attempts_at.get(work, ''))

    queues = {name: [] for name in ('releases', 'screenings', 'showing', 'archive')}
    for identifier, rows in groups.items():
        dated = [row for row in rows if row.get('start_date')]
        future = [row for row in dated if row['start_date'] >= today[:len(row['start_date'])]]
        undated = [row for row in rows if not row.get('start_date')]
        if future:
            row = min(future, key=lambda row: row['start_date'])
            queue = 'screenings' if row['event_type'] in ('cinema_screening', 'festival_screening') else 'releases'
        elif undated:
            row, queue = undated[0], 'showing'
        else:
            row, queue = max(dated, key=lambda row: row['start_date']), 'archive'

        prior = with_verified_title(row, records.get(identifier, {}), shared)
        work = title_work(row)
        last_title_check = max(prior.get('title_checked_at', ''), title_checks.get(work, ''))
        programme = is_programme(row)
        series = row.get('streaming_format') in SERIES_FORMATS
        verify_title = (not programme and (not series or bool(work))
                        and not prior.get('title_zh') and last_title_check <= retry_title_after)
        has_poster = prior.get('poster_url') or any(row.get('poster_url') for row in rows)
        has_art = has_poster or any(item.get('artwork_url') for item in (prior, *rows))
        profile_source = row.get('source_id') in ('apple-tv', 'image-forum', 'eurospace', 'cinema-vera') or urlsplit(
            row.get('programme_url') or row.get('evidence_url') or '').hostname == 'eiga.com'
        needs_profile = profile_source and not any(item.get('profile', {}).get('text') for item in (prior, *rows))
        fill_profile = (needs_profile or not (has_art if programme or series else has_poster)) and prior.get('checked_at', '') <= retry_art_after
        if not (verify_title or fill_profile):
            continue
        last_attempt = max(last_title_check, title_attempts_at.get(work, ''), prior.get('title_attempted_at', ''))
        queues[queue].append((identifier, row, work, verify_title, last_attempt, fill_profile))

    for name, candidates in queues.items():
        candidates.sort(key=lambda item: item[1].get('start_date', ''), reverse=name == 'archive')
        candidates.sort(key=lambda item: (not item[3], item[4]))
        queues[name] = deque(candidates)

    # Interleave releases, screenings, undated in-cinema listings and older films even when a run times out.
    order = ('releases', 'screenings', 'showing', 'releases', 'screenings',
             'releases', 'showing', 'screenings', 'releases', 'archive')
    batch, queued = [], set()
    while any(queues.values()):
        for name in order:
            if not queues[name]:
                continue
            candidate = queues[name].popleft()
            _, _, work, verify_title, _, _ = candidate
            if verify_title and work:
                if work in queued:
                    continue
                queued.add(work)
            batch.append(candidate)

    def resolve(candidate):
        identifier, row, work, verify_title, _, fill_profile = candidate
        try:
            facts = lookup.resolve(row, previous=records.get(identifier, {}), verify_title=verify_title, refresh_details=fill_profile)
        except (KeyError, TypeError, ValueError, AttributeError):
            facts = {'title_lookup_failed': True}
        return identifier, row, work, verify_title, facts

    updated, title_attempts, title_matches, title_deferred = 0, 0, 0, 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        for offset in range(0, len(batch), 5):
            if updated >= limit or time.monotonic() >= deadline:
                break
            window = [item for item in batch[offset:offset+5] if records.get(item[0], {}).get('checked_at') != now]
            for identifier, row, work, verify_title, facts in pool.map(resolve, window[:limit-updated]):
                deferred = facts.pop('title_lookup_failed', False)
                equivalent = {identifier}
                if facts.get('programme_start') and facts.get('programme_end'):
                    title = name_key(work_title(row['title_original']))
                    equivalent.update(key for key, day in vera_titles[title]
                                      if facts['programme_start'] <= day <= facts['programme_end'])
                for key in equivalent:
                    previous_record = records.get(key, {})
                    merged = {**previous_record, **{name: value for name, value in facts.items() if value},
                              'source_title': row['title_original'], 'checked_at': now}
                    if work:
                        merged['title_work'] = work
                    if verify_title and not deferred:
                        merged['title_checked_at'] = now
                    if verify_title:
                        merged['title_attempted_at'] = now
                    if facts.get('profile'):
                        saved = previous_record.get('profile', {})
                        profile = facts['profile']
                        if saved.get('language') in ('zh', 'zh-CN') and profile.get('language') not in ('zh', 'zh-CN'):
                            profile = {key: value for key, value in profile.items() if key not in ('text', 'language', 'source_url')}
                        merged['profile'] = {**saved, **profile}
                    records[key] = merged
                updated += 1
                title_attempts += bool(verify_title and not deferred)
                title_deferred += bool(verify_title and deferred)
                title_matches += bool(verify_title and facts.get('title_zh'))
    films = {key: rows for key, rows in groups.items() if not is_programme(rows[0])}
    shared = verified_titles(works, records)

    def with_published_art(identifier, rows):
        artwork = {field: row[field] for row in rows for field in ART_FIELDS if row.get(field)}
        return {**artwork, **with_verified_title(rows[0], records.get(identifier, {}), shared)}

    available = [with_published_art(key, rows) for key, rows in films.items()]
    programmes = [with_published_art(key, groups[key]) for key in groups.keys() - films.keys()]
    active = [with_published_art(key, rows) for key, rows in films.items()
              if any(row.get('start_date') and row['start_date'] >= today[:len(row['start_date'])] for row in rows)]
    showing = [with_published_art(key, rows) for key, rows in films.items() if any(not row.get('start_date') for row in rows)]
    report = {'checked_at': instant.isoformat(), 'looked_up_this_run': updated, 'works': len(films),
              'title_attempts_this_run': title_attempts, 'title_matches_this_run': title_matches,
              'title_deferred_this_run': title_deferred,
              'award_pages_available': len(awards), 'award_pages_refreshed': refreshed_awards,
              'award_matches_this_run': len(award_matches),
              'with_douban_title': sum(bool(record.get('title_zh')) for record in available),
              'with_poster': sum(bool(record.get('poster_url')) for record in available),
              'with_artwork': sum(bool(record.get('poster_url') or record.get('artwork_url')) for record in available),
              'programmes_with_artwork': sum(bool(record.get('artwork_url')) for record in programmes),
              'active_works': len(active), 'active_with_douban_title': sum(bool(record.get('title_zh')) for record in active),
              'active_with_poster': sum(bool(record.get('poster_url')) for record in active),
              'active_with_artwork': sum(bool(record.get('poster_url') or record.get('artwork_url')) for record in active),
              'active_checked': sum(bool(record.get('checked_at')) for record in active),
              'now_showing_works': len(showing),
              'now_showing_with_douban_title': sum(bool(record.get('title_zh')) for record in showing),
              'request_failures': dict(lookup.errors), 'request_failure_reasons': lookup.error_reasons}
    return {'schema_version': 1, 'report': report, 'records': records, 'douban_awards': awards}
