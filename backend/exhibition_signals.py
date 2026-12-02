"""Offline matches against the existing news snapshot, venue register and artist cache."""
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from .exhibition_artists import ArtistIndex, name_candidate
from .exhibitions import config, normalized
from .storage import ROOT

VENUES = ROOT / 'config/venues-jp.json'
ARTISTS = ROOT / 'data/artist-notability.json'

TITLE_PREFIX = re.compile(
    r'^(?:【[^】]{1,45}】|\[(?:[^\]]{1,45})\])\s*|^(?:(?:春|夏|秋|冬)(?:季)?の)?(?:(?:特別企画展|特集展示|企画展示|特別陳列|特別展|企画展|展覧会|特集展)'
    r'|第[0-9]+回(?:展覧会)?|[^「『【]{0,30}?(?:開館|開園|生誕|没後)\s*\d+\s*周年記念(?:展)?)'
    r'[\s:：・「『【(\[－–—]*'
)
PERSON_SOURCE = re.compile(r'プレスリリース(?:の転載|を転載|から転載)|転載(?:元|記事)|PR\s*TIMES|'
                           r'^(?:press release|sponsored content|advertorial)\b|originally published (?:by|in|on)', re.I)
JP_MEDIA = {'artexhibition', 'tokyo-art-beat', 'bijutsutecho', 'ima', 'art-it-jp', 'artnews-japan'}

GIVEAWAY = re.compile(
    r'(?:招待券|鑑賞券|入場券|チケット).{0,30}(?:プレゼント|贈呈|当選|差し上げ|\d+\s*(?:組|名))|'
    r'(?:プレゼント|贈呈).{0,20}(?:招待券|鑑賞券|入場券|チケット)|'
    r'\b(?:ticket giveaway|win (?:free )?tickets)\b', re.I,
)
ART_IT_LISTING = re.compile(r'\s[@＠]\s*|[@＠]\s|/admin_(?:ed_pics|expht)/')
COMPILATION = re.compile(
    r'(?:に開幕した|今週|今月|今秋|今冬|注目の|おすすめ|見逃せない|これから|開催中の|開催予定の)'
    r'[^。！？]{0,20}(?:美術展|展覧会|ギャラリー)|(?:美術展|展覧会)[・とや、\s]*(?:展覧会)?\s*\d+|'
    r'\b(?:[0-9]+ (?:art |museum )?exhibitions|exhibitions to see|exhibition roundup)\b', re.I,
)
ADDRESS = re.compile(
    r'(?:都|道|府|県|区|市).{0,18}(?:丁目|番地|\d+[-−]\d+)|'
    r'^(?:東京都|北海道|.{2,4}[都府県]).{1,8}[市区町村]|(?:徒歩|駅(?:東口|西口|南口|北口)|[0-9]+\s*(?:階|F\b))',
    re.I,
)
ANNOTATION = re.compile(r'\([ぁ-ゖ]{2,18}\)')
ROMAN = re.compile(r'(?<![a-zA-Z])(?:XII|XI|IX|VIII|VII|VI|IV|III|II|V|X|I)(?![a-zA-Z])')
ARABIC = {roman: str(n) for n, roman in enumerate('I II III IV V VI VII VIII IX X XI XII'.split(), 1)}
SUBTITLE = re.compile(r'\s*[:―–—~〜]\s*|\s+[-ー]\s*|(?<=[^\x00-\x7f])-(?=[^\x00-\x7f])')


def identity_url(value):
    parts = urlsplit(value or '')
    host = (parts.hostname or '').removeprefix('www.')
    query = sorted((key, val) for key, val in parse_qsl(parts.query) if not key.startswith('utm_') and key not in ('fbclid','gclid'))
    return host, unquote(parts.path).rstrip('/') + ('?' + urlencode(query) if query else '')


def title_core(value):
    text = (value or '').strip()
    while True:
        next_text = TITLE_PREFIX.sub('', text, count=1)
        if next_text != text:
            text = next_text
        elif text[:1] in ('「', '『') and text.endswith({'「':'」', '『':'』'}[text[0]]):
            text = text[1:-1].strip()
        else:
            return text


def venue_name_key(value):
    name = unicodedata.normalize('NFKC', value or '').strip()
    name = re.sub(r'^(?:【[^】]+】|\[[^\]]+\])\s*', '', name)
    name = re.sub(r'\(([^()]*)\)', lambda match: '' if ADDRESS.search(match[1]) else match[0], name)
    return normalized(name.replace('®', ''))


def edition_titles(value):
    # Only a prolonged-sound mark between digits is a hyphen. Preserve
    # normal katakana and the digits that distinguish numbered editions.
    text = title_core(unicodedata.normalize('NFKC', value or ''))
    text = re.split(r'[/／|｜]\s*(?:同時開催|併催)\s*[:：]?', text, maxsplit=1)[0].strip()
    text = ANNOTATION.sub('', text)
    text = re.sub(r'(?<=\d)[ー−‐‑‒–—―](?=\d)', '-', text)
    text = ROMAN.sub(lambda match: ARABIC[match[0]], text)
    full = normalized(text)
    main = SUBTITLE.split(text, maxsplit=1)[0].strip(' 「『」』')
    principal = normalized(main.removesuffix('展'))
    variants = {principal, full}
    for quote in re.finditer(r'[「『“"]([^」』”"]{3,})', text):
        credit = name_candidate(text[:quote.start()].strip())
        subject = SUBTITLE.split(quote[1], maxsplit=1)[0]
        variants.add(normalized((credit or '') + subject))
    for match in re.finditer(r'(?:^|\s)([㐀-鿿々]{3,6})(?:個展|作品展|回顧展|展)\s+(.+)$', text):
        variants.add(normalized(match[1] + match[2]))
        if match.start() == 0:
            variants.add(normalized(match[1]))
    if match := re.fullmatch(r'([A-Za-z][A-Za-z\s]+?)\s+([㐀-鿿々]{3,6})', text):
        variants.add(normalized(match[2] + match[1]))
    return full, variants - {''}


def title_similarity(first, second):
    if len(first) < 6 or len(second) < 6 or set(re.findall(r'\d+', first)) != set(re.findall(r'\d+', second)):
        return 0
    return SequenceMatcher(None, first, second, autojunk=False).ratio()


def same_edition(first, second):
    left, parts_left = first
    right, parts_right = second
    if not left or not right:
        return False
    if any(len(text) >= 3 for text in parts_left & parts_right):
        return True
    short, long = sorted((left, right), key=len)
    if len(short) >= 5 and short in long:
        return True
    for short_key, long_title in ((parts_left, right), (parts_right, left)):
        if any(4 <= len(key) <= 6 and long_title.startswith(key) and (key + '展' in short_key)
               for key in short_key):
            return True
    if len(short) >= 6 and abs(len(left) - len(right)) <= 1:
        index = next((i for i, (a, b) in enumerate(zip(short, long)) if a != b), len(short))
        if short[index + (len(short) == len(long)):] == long[index + 1:]:
            if re.findall(r'\d+', short) == re.findall(r'\d+', long):
                return True
    return title_similarity(left, right) >= 0.9


def load_entries(path, key):
    return json.loads(path.read_text(encoding='utf-8'))[key] if path.is_file() else []


class VenueRegister:
    def __init__(self, venues):
        self.aliases = defaultdict(list)
        self.prefectures = {venue_name_key(name) for _, name, *_ in config()['prefectures']}
        for venue in venues:
            for alias in [venue['name'], *venue.get('aliases', [])]:
                self.aliases[venue_name_key(alias)].append(venue)

    def match(self, row):
        if row.get('country') not in (None, 'JP'):
            return None
        for name in (row.get('venue_name'), row.get('venue')):
            key = venue_name_key(name)
            if not key or key in self.prefectures:
                continue
            exact = {v['id']: v for v in self.aliases.get(key, [])
                     if not row.get('prefecture') or v.get('prefecture') == row['prefecture']}
            if len(exact) == 1:
                return next(iter(exact.values()))
        return None


def editorial_path(url):
    host, path = identity_url(url)
    path = path.partition('?')[0]
    if (not host or not path or urlsplit(url).scheme != 'https' or host == 'museum.or.jp'
            or (host == 'artexhibition.jp' and (not path.startswith('/topics/') or '/members/' in path))
            or (host == 'tokyoartbeat.com' and not path.startswith('/articles/'))
            or (host == 'bijutsutecho.com' and not path.startswith('/magazine/'))
            or (host == 'art-it.asia' and path.startswith('/campaign/'))):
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
            titles = [value for value in (head, record.get('title_zh'), record.get('editorial_title_zh'),
                                          record.get('translated_title_zh'), record.get('title_en')) if value]
            if (any(GIVEAWAY.search(unicodedata.normalize('NFKC', title)) for title in titles)
                    or (host == 'art-it.asia' and (ART_IT_LISTING.search(head) or ART_IT_LISTING.search(url)))):
                continue
            headlines = [normalized(title) for title in titles]
            if not any(headlines):
                continue
            lead = ' '.join([*headlines, normalized(excerpt[:700]), normalized(text[:5000])])
            item = {
                'url': url, 'source': source or host, 'editor': 'artnews' if source == 'artnews-japan' else host,
                'international': (source not in JP_MEDIA and
                                  (local.get('publisher_country') not in (None, '', 'JP') or
                                   (not local.get('publisher_country') and record.get('language') not in (None, '', 'ja')))),
                'headlines': headlines, 'lead': lead,
                'compilation': bool(COMPILATION.search(head)), 'day': (record.get('published_at') or '')[:10],
                'paragraphs': [head, excerpt[:420], text[:3200]],
                'copy_key': normalized(text[:320]) if len(text) >= 260 else '',
            }
            index = len(self.rows)
            self.rows.append(item)
            self.by_url[identity_url(url)].append(index)
            for token in {headline[i:i+4] for headline in headlines for i in range(len(headline)-3)}:
                self.by_token[token].append(index)

    def match(self, members, venue, evidence):
        row = members[0]
        names = {item.get('venue') for item in members}
        names.update(item.get('venue') for item in evidence)
        if venue:
            names.update([venue['name'], *venue.get('aliases', [])])
        venues = {key for name in names if len(key := normalized(name)) >= 4}
        urls = {identity_url(item.get('url')) for item in evidence}
        titles = [*(item.get(key) for item in members for key in ('title_original', 'title_zh', 'title_en')),
                  *(item.get('title') for item in evidence)]
        keys = {key for title in titles if title for key in edition_titles(title)[1]
                if len(key) >= 5 and not key.isdecimal()}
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
            named = any(key in headline for key in keys for headline in item['headlines'])
            if item['compilation'] and not named:
                continue
            if index not in direct:
                # An earlier edition of a recurring show can have the same name.
                if day and ((end and day > end) or (earliest and day < earliest)):
                    continue
                if not any(name in item['lead'] for name in venues):
                    continue
                if not named:
                    continue
            if item['editor'] in seen or (item['copy_key'] and item['copy_key'] in copy_keys):
                continue
            seen.add(item['editor'])
            if item['copy_key']:
                copy_keys.add(item['copy_key'])
            picked.append(item)
        points = (0, 5, 9, 12)[min(3, len(picked))] + 3 * any(i['international'] for i in picked)
        return points, picked
