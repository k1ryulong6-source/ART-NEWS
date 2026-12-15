"""Identify duplicate editions and tightly scoped announcements for the news list."""
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit

from .news_signals import development
from .frontpage import APPOINTMENT, ARCHITECTURE, EVENTS, REPORTING, frontpage_signals

EDITION = re.compile(r'第\s*(\d{1,3})\s*(?:回|届|屆)|\b(\d{1,3})(?:st|nd|rd|th|ª|ème|e)\b', re.I)
JAPANESE_APPOINTMENT = re.compile(r'キュレーター.{0,65}(?:任命|就任)|(?:任命|就任).{0,30}キュレーター')
SEPARATE_ANGLE = re.compile(
    r'\b(?:pavilions?|jur(?:y|ies)|resign\w*|withdraw\w*|replac\w*|react\w*|protest\w*)\b'
    r'|pavillon|padiglione|パビリオン|日本館|国家館|国家馆|國家館|评委|評委|審査員|審査委員|辞任|辞职|辭職|更换|回應|回应'
)


def article_url(value):
    try:
        url = urlsplit(value or '')
        if url.scheme not in ('https', 'http') or not url.hostname:
            return None
        query = tuple(sorted((key, val) for key, val in parse_qsl(url.query, keep_blank_values=True)
                             if not key.lower().startswith('utm_') and key.lower() not in ('fbclid', 'gclid')))
        return url.hostname.removeprefix('www.'), url.port, url.path.rstrip('/') or '/', query
    except ValueError:
        return None


def published_at(row):
    try:
        instant = datetime.fromisoformat(row.get('published_at') or '')
    except (ValueError, TypeError):
        return None
    return instant.astimezone(timezone.utc) if instant.tzinfo else instant.replace(tzinfo=timezone.utc)


def words(value):
    return tuple(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', value or '').casefold()))


def appointment(row):
    if row.get('kind') != 'news':
        return None
    original = row.get('title_original') or ''
    title = unicodedata.normalize('NFKC', original).casefold()
    if REPORTING.search(title) or SEPARATE_ANGLE.search(title):
        return None
    signal = frontpage_signals(row, {})
    if signal['category'] == 'service':
        return None
    story = signal.get('story', '')
    if not story.endswith(':curator'):
        if not JAPANESE_APPOINTMENT.search(title):
            return None
        topic = next((key for desk, key, pattern in EVENTS if desk == row.get('channel') and pattern.search(title)), None)
        if not topic:
            return None
        if topic == 'venice' and ARCHITECTURE.search(title):
            topic = 'venice-architecture'
        story = topic + ':curator'
    if not (APPOINTMENT.search(title) or JAPANESE_APPOINTMENT.search(title) or '芸術監督に' in title):
        return None
    years = set(re.findall(r'(?<!\d)20\d{2}(?!\d)', title))
    year = next(iter(years)) if len(years) == 1 else None
    if not years:
        # Some reports name the next edition and open with its event dates.
        match = re.match(r'\s*(20\d{2})年\s*\d{1,2}月\d{1,2}日から', row.get('excerpt_original') or '')
        year = match[1] if match else None
    ordinal = EDITION.search(original)
    return story, year, (ordinal[1] or ordinal[2]) if ordinal else None


def news_groups(rows):
    """Return group IDs for repeated articles without removing anything from the archive."""
    parents, aliases, announcements, edition_years = {}, {}, [], defaultdict(set)

    def root(identifier):
        while parents.get(identifier, identifier) != identifier:
            identifier = parents[identifier]
        return identifier

    def join(key, identifier):
        first = aliases.setdefault(key, identifier)
        left, right = sorted((root(first), root(identifier)))
        if left != right:
            parents[right] = left
            parents.setdefault(left, left)

    for row in rows:
        if row.get('is_demo'):
            continue
        identifier = row['id']
        if url := article_url(row.get('canonical_url')):
            join(('url', url), identifier)
        instant = published_at(row)
        if instant is None and row.get('source_id') == 'tate-press':
            # The index gives a calendar day only. Use it solely to match
            # announcements, without altering freshness or published_at.
            try:
                instant = datetime.strptime(row.get('excerpt_original') or '', '%d %b %Y').replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        if instant is None:
            continue
        title = words(row.get('title_original'))
        lead = words(row.get('excerpt_original'))
        if len(title) >= 5 and len(''.join(lead)) >= 60:
            join(('syndicated', title, lead, instant.date()), identifier)
            if source := row.get('source_id'):
                loose_title = tuple(word for word in title if word not in ('of', 'for', 'the'))
                join(('version', source, instant, loose_title, lead), identifier)
        if signal := development(row):
            announcements.append((instant, identifier, signal['story'], signal.get('edition_year'), None))
        elif match := appointment(row):
            story, year, ordinal = match
            if year and ordinal:
                edition_years[story, ordinal].add(year)
            announcements.append((instant, identifier, story, year, ordinal))

    # Infer a missing year only from a unique dated edition within the
    # announcement window. Never bridge conflicting years via a generic title.
    dated = defaultdict(list)
    for stamp, _, story, year, _ in announcements:
        if year:
            dated[story].append((stamp, year))
    windows = {}
    for instant, identifier, story, year, ordinal in sorted(announcements):
        if not year and not ordinal and not story.endswith(':curator'):
            close = {value for stamp, value in dated[story] if abs(stamp - instant) <= timedelta(days=3)}
            if len(close) > 1:
                continue
            year = next(iter(close), 'undated')
        known = edition_years.get((story, ordinal), set())
        if len(known) > 1 or (not year and not ordinal):
            continue
        edition = year or (next(iter(known)) if known else 'edition-' + ordinal)
        key = story, edition
        if key not in windows or instant - windows[key] > timedelta(days=3):
            windows[key] = instant
        join(('announcement', key, windows[key]), identifier)
    return {identifier: root(identifier) for identifier in parents}
