"""Offline matches against the existing news snapshot, venue register and artist cache."""
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from .exhibitions import normalized
from .storage import ROOT

VENUES = ROOT / 'config/venues-jp.json'
ARTISTS = ROOT / 'data/artist-notability.json'

TITLE_PREFIX = re.compile(
    r'^(?:(?:春|夏|秋|冬)(?:季)?の)?(?:(?:特別企画展|特集展示|企画展示|特別陳列|特別展|企画展|展覧会|特集展)'
    r'|[^「『【]{0,30}?(?:開館|開園|生誕|没後)\s*\d+\s*周年記念(?:展)?)'
    r'[\s:：・「『【(\[－–—]*'
)
GROUP = re.compile(r'グループ展|合同展|二人展|三人展|[2-9]人展|群展|group (?:show|exhibition)|[2-9]名の(?:作家|アーティスト)', re.I)
ATTRIBUTION = re.compile(r'^(?:(?:出品|参加|招待)作家|出展アーティスト|Artists?|Featuring)\s*[:：]', re.I)
ARTIST_ROLE = re.compile(r'^[\s、]*(?:による|の)?\s*(?:作品|原画|新作|個展|回顧展|旧作|写真|展覧会|展を|から導き出した|《)')
NOT_ARTIST_ROLE = re.compile(r'^\s*(?:賞|美術館|博物館|財団|記念館|文化館|学園|大賞)')
ASCII_WORD = re.compile(r'[a-z0-9]', re.I)
PERSON_SOURCE = re.compile(r'プレスリリース(?:の転載|を転載|から転載)|転載(?:元|記事)|PR\s*TIMES|'
                           r'^(?:press release|sponsored content|advertorial)\b|originally published (?:by|in|on)', re.I)
JP_MEDIA = {'artexhibition', 'tokyo-art-beat', 'bijutsutecho', 'ima', 'art-it-jp', 'artnews-japan'}


def identity_url(value):
    parts = urlsplit(value or '')
    host = (parts.hostname or '').removeprefix('www.')
    query = sorted((key, val) for key, val in parse_qsl(parts.query) if not key.startswith('utm_') and key not in ('fbclid','gclid'))
    return host, unquote(parts.path).rstrip('/') + ('?' + urlencode(query) if query else '')


def title_core(value):
    text = (value or '').strip(' 「『【')
    while True:
        next_text = TITLE_PREFIX.sub('', text, count=1)
        if next_text == text:
            return text.strip(' 「『【」』】')
        text = next_text


def load_entries(path, key):
    return json.loads(path.read_text(encoding='utf-8'))[key] if path.is_file() else []


class VenueRegister:
    def __init__(self, venues):
        self.aliases = defaultdict(list)
        for venue in venues:
            for alias in [venue['name'], *venue.get('aliases', [])]:
                self.aliases[normalized(alias)].append(venue)

    def match(self, row):
        if row.get('country') not in (None, 'JP'):
            return None
        for name in (row.get('venue_name'), row.get('venue')):
            exact = {v['id']: v for v in self.aliases.get(normalized(name), [])
                     if not row.get('prefecture') or v.get('prefecture') == row['prefecture']}
            if len(exact) == 1:
                return next(iter(exact.values()))
        return None


def editorial_path(url):
    host, path = identity_url(url)
    path = path.partition('?')[0]
    if (not host or not path or urlsplit(url).scheme != 'https' or host == 'museum.or.jp'
            or (host == 'artexhibition.jp' and not path.startswith('/topics/'))
            or (host == 'tokyoartbeat.com' and not path.startswith('/articles/'))
            or (host == 'bijutsutecho.com' and not path.startswith('/magazine/'))):
        return False
    return not re.search(r'/press(?:-release|room)|/syndicat|/advertorial|/exhibitions(?:/|$)', path, re.I)


class ReportIndex:
    def __init__(self, content=(), sources=()):
        self.by_url = defaultdict(list)
        self.by_token = defaultdict(list)
        self.rows = []
        source_meta = {s['id']: s for s in sources}
        for record in content:
            url = record.get('canonical_url')
            source = record.get('source_id') or ''
            local = source_meta.get(source, {})
            head = record.get('title_original') or ''
            excerpt = record.get('excerpt_original') or ''
            text = record.get('article_text') or ''
            if (not url or record.get('is_demo') or record.get('channel') not in (None, 'art', 'photography')
                    or local.get('source_type') in ('official', 'press_release', 'aggregator')
                    or not editorial_path(url)
                    or any(PERSON_SOURCE.search(value) for value in (head, record.get('article_author') or '', excerpt[:350]))
                    or PERSON_SOURCE.search(text[:200])):
                continue
            host = identity_url(url)[0]
            short = normalized(' '.join((head, record.get('title_zh') or '',
                                         record.get('translated_title_zh') or '', excerpt[:420])))
            lead = short + normalized(text[:3200])
            if not short:
                continue
            item = {
                'url': url, 'source': source or host, 'editor': 'artnews' if source == 'artnews-japan' else host,
                'international': (source not in JP_MEDIA and
                                  (local.get('publisher_country') not in (None, '', 'JP') or
                                   (not local.get('publisher_country') and record.get('language') not in (None, '', 'ja')))),
                'headline': short, 'lead': lead, 'day': (record.get('published_at') or '')[:10],
                'paragraphs': [head, excerpt[:420], text[:3200]],
                'copy_key': normalized(text[:320]) if len(text) >= 260 else '',
            }
            index = len(self.rows)
            self.rows.append(item)
            self.by_url[identity_url(url)].append(index)
            for token in {short[i:i+4] for i in range(len(short)-3)}:
                self.by_token[token].append(index)

    def match(self, members, venue, evidence):
        row = members[0]
        names = {item.get('venue') for item in members}
        names.update(item.get('venue') for item in evidence)
        if venue:
            names.update([venue['name'], *venue.get('aliases', [])])
        venues = {key for name in names if len(key := normalized(name)) >= 4}
        urls = {identity_url(item.get('url')) for item in evidence}
        keys = {normalized(title_core(title)) for title in [
            *(item.get('title_original') for item in members), *(item.get('title_zh') for item in members),
            *(item.get('title') for item in evidence)
        ]} - {''}
        candidates = {idx for url in urls for idx in self.by_url.get(url, ())}
        direct = set(candidates)
        for key in keys:
            if len(key) >= 5:
                tokens = (key[i:i+4] for i in (0, (len(key)-4)//2, len(key)-4))
                lists = [self.by_token.get(token, ()) for token in tokens]
                candidates.update(min(lists, key=len))
        seen, copy_keys = set(), set()
        picked = []
        start, end = row.get('start_date') or '', row.get('end_date') or ''
        earliest = (date.fromisoformat(start) - timedelta(days=180)).isoformat() if re.fullmatch(r'\d{4}-\d{2}-\d{2}',start) else ''
        for index in sorted(candidates, key=lambda i: (i not in direct, not self.rows[i]['international'], i)):
            item = self.rows[index]
            day = item['day']
            if index not in direct:
                # An earlier edition of a recurring show can have the same name.
                if day and ((end and day > end) or (earliest and day < earliest)):
                    continue
                if not any(name in item['lead'] for name in venues):
                    continue
                if not any(len(key) >= 5 and key in item['headline'] for key in keys):
                    continue
            if item['editor'] in seen or (item['copy_key'] and item['copy_key'] in copy_keys):
                continue
            seen.add(item['editor'])
            if item['copy_key']:
                copy_keys.add(item['copy_key'])
            picked.append(item)
        points = (0, 5, 9, 12)[min(3, len(picked))] + 3 * any(i['international'] for i in picked)
        return points, picked


class ArtistIndex:
    def __init__(self, entries):
        aliases = defaultdict(list)
        for artist in entries:
            for name in {artist['name'], *artist.get('aliases', [])}:
                key = normalized(name)
                if len(key) >= 3:
                    aliases[key].append(artist)
        self.aliases = aliases
        keys = [key for key, artists in aliases.items() if len({p['qid'] for p in artists}) == 1]
        self.pattern = re.compile('|'.join(map(re.escape, sorted(keys, key=lambda k: (-len(k), k))))) if keys else None

    def score(self, members, official_text):
        if not self.pattern:
            return 0, [], 'unknown'
        titles = ' '.join(dict.fromkeys(title for row in members for title in
                          [row.get('title_original'), *(ev.get('title') for ev in row.get('evidence', []))] if title))
        names = {}
        def collect(value, from_title):
            text = unicodedata.normalize('NFKC', value).casefold()
            chars = [(i, c) for i, c in enumerate(text) if c.isalnum()]
            is_credit = bool(ATTRIBUTION.match(text.strip()))
            for match in self.pattern.finditer(''.join(c for _, c in chars)):
                first, last = chars[match.start()][0], chars[match.end()-1][0]+1
                before, after = text[first-1:first] if first else '', text[last:]
                if (match[0].isascii() and (ASCII_WORD.match(before) or ASCII_WORD.match(after))) or NOT_ARTIST_ROLE.match(after):
                    continue
                caption = not text[:first].strip() and after.lstrip().startswith('《')
                named_artist = re.search(r'(?:美術家|写真家|画家|彫刻家|作家|アーティスト)\s*[・の:：]?\s*$',text[max(0,first-16):first])
                if not (from_title or is_credit or caption or ((named_artist or '本展' in text or '出品' in text) and ARTIST_ROLE.match(after))):
                    continue
                artist = self.aliases[match[0]][0]
                names.setdefault(artist['qid'], artist)
                if len(names) == 3:
                    return
        collect(titles, True)
        group = len(names) > 1 or bool(GROUP.search(' '.join((titles,*official_text[:3]))))
        if not names or group:
            for text in official_text:
                if len(names) == 3:
                    break
                collect(text, False)
        people = list(names.values())
        if not people:
            return 0, [], 'unknown'
        def points(artist):
            n = artist['sitelinks']
            return 20 if n >= 40 else 14 if n >= 15 else 8 if n >= 5 else 3
        return round(max(map(points, people)) * (0.8 if group or len(people)>1 else 1), 2), people, 'matched'
