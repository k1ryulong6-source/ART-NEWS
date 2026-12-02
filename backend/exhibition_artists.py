"""Extract exhibition credits before resolving exact names in the offline cache."""
import re
import unicodedata
from collections import defaultdict

from .exhibitions import normalized

YEAR = re.compile(r'^(?:(?:生誕|没後|歿後)\s*\d+\s*(?:周年|年)(?:記念)?\s*|\[[^\]]+\]\s*)+')
SHOW_TYPE = re.compile(r'^(?:特別企画|特別|特集|企画|新収蔵|巡回)(?:展覧会|展示|展)[\s:「『・]*')
SHOW_SUFFIX = re.compile(r'(?:大回顧展|回顧展|作品展|写真展|原画展|個展|二人展|三人展|展)$')
GROUP = re.compile(r'グループ展|合同展|[二三四五六2-9]人展|群展|group (?:show|exhibition)|[2-9一二三四五六七八九]名の(?:作家|アーティスト)', re.I)
CREDIT = re.compile(r'^(?:(?:主な|主要な)?(?:出品|参加|招待|出展)(?:作家|アーティスト)|作家名|作家|Artists?|Featuring)\s*:', re.I)
PERSON_ROLE = re.compile(r'(?:美術家|写真家|画家|彫刻家|作家|アーティスト)\s*[・:の]?\s*(.{2,55}?)(?=氏|さん|による|の(?:作品|写真|絵画|個展|回顧展|展覧会)|\s*\(|[,、。])')
SUBJECT = re.compile(r'(?:本展(?:覧会)?(?:では|は|に)|出品(?:作家|作品)\s*[:、])\s*(.{2,60}?)(?=の(?:作品|原画|絵画|写真|制作|創作|業績|回顧展|個展)|による(?:作品|展覧会|展示|個展))')
CJK = r'[㐀-鿿々]'
KATAKANA = r'[ァ-ヺー]'
LATIN_WORD = r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[’'.-][A-Za-zÀ-ÖØ-öø-ÿ]+)*"
NON_PERSON = re.compile(
    r'美術館|博物館|記念館|大学|図書館|ギャラリー|コレクション|ミュージアム|所蔵|収蔵|館蔵|'
    r'研究|文化|歴史|アート|イラスト|アニメ|カメラ|モダン|デザイン|ギフト|イベント|ポートレート|美術|芸術|写真|工芸|絵画|屏風|企画|公募|開館|展示|展覧|記念|作家|風景|'
    r'特集|作品|受賞|記録|常設|限定|世界|展覧会|カレンダー|市民|映画|物語|古代|現代|今昔|'
    r'横断|入門|名品|創造|季節|巡礼|仏像|季刊|同志|古典|博覧会|収集|同時開催|専門|特別|特設|招待|受賞|上映|絵本|肖像|主義|イベント|プログラム|留学生|宝物|年記念|第[0-9一二三]|を見る|となった|です|でした|であり|について|を通じ|^の|^による|^この|^その|^は|^が|^に[はの]|^を|[をがに]$|'
    r'抱えて|いつの|試みます|ニューウェーブ|チュートリアル|エジプト|クリスマス|バザール|\b(?:mystery|tutankhamen|art|gallery|museum|collection|exhibit(?:ion)?|festival|design|artworks?|workshop|'
    r'project|photography|open|annual|studio|winter|summer|works|group|modern|contemporary|'
    r'archive|century|edition|new|school|show|image|world|room|garden|artistic|biennale)\b', re.I,
)
UNKNOWN = {'未記載の展', '未記載', 'テーマ', '知られざる', 'アート', 'アニメーション', 'コレクション', 'フランス', 'パリ'}


def display_text(value):
    return unicodedata.normalize('NFKC', value or '').strip().strip('「」『』')


def name_candidate(value, explicit=False):
    name = value.strip(' \t「」『』【】[]*・,、')
    if not name or name in UNKNOWN or NON_PERSON.search(name):
        return None
    # One-word aliases are only candidates in a structured credit.
    if re.fullmatch(fr'{LATIN_WORD}(?:\s+{LATIN_WORD}){{1,3}}', name):
        return name
    if explicit and len(name) >= 2 and re.fullmatch(LATIN_WORD, name):
        return name
    if name.endswith(('展', 'たこ', 'ます', 'です', 'めぐる')):
        return None
    if re.fullmatch(fr'{CJK}{{1,3}}\s+{CJK}{{1,3}}', name):
        return name
    if re.fullmatch(fr'{CJK}{{3,6}}|{CJK}{{1,4}}[ぁ-ゖァ-ヺー]{{2,6}}|[ぁ-ゖ]{{2,5}}{CJK}{{1,4}}', name):
        return name
    if re.fullmatch(fr'{KATAKANA}{{2,10}}(?:[・=]{KATAKANA}{{2,11}}){{1,3}}', name):
        return name
    if explicit and re.fullmatch(fr'{KATAKANA}{{3,10}}|[ぁ-ゖ]{{3,8}}', name):
        return name
    return None


def credit_names(value, explicit=False):
    whole = name_candidate(value, explicit)
    if whole:
        return [whole]
    chunks = re.split(r'\s+(?:and|&)\s+|[×✕+&、,/;]|\s*と\s*|(?<=[㐀-鿿々])・(?=[㐀-鿿々])', value, flags=re.I)
    return [name for chunk in chunks if (name := name_candidate(chunk, explicit))]


def title_names(value):
    title = YEAR.sub('', display_text(value))
    title = SHOW_TYPE.sub('', title).lstrip('「『×〜~ ')
    names = []
    for pair in re.findall(r'(?<!\S)([^\s]+(?:[×✕][^\s]+)+)', title):
        names.extend(credit_names(pair))
    # Prefer the complete artist field ahead of a colon, opening quote or show suffix.
    prefix = re.split(r'[「『:|｜―—–〜~]|\s+ー', title, maxsplit=1)[0].strip()
    if prefix != title:
        names.extend(credit_names(SHOW_SUFFIX.sub('', prefix), explicit=True))
    for match in re.finditer(r'(?:^|\s)([^「」『』:―〜]+?)(大回顧展|回顧展|作品展|写真展|原画展|個展|[二三四五六2-9]人展|展)(?=$|[\s「」:―—〜])', title):
        phrase = match[1].strip()
        choices = [phrase]
        if ' ' in phrase:
            choices.extend(phrase.split()[-n:] for n in (2, 1))
        for choice in choices:
            candidate = ' '.join(choice) if isinstance(choice, list) else choice
            person = name_candidate(candidate, explicit=bool(re.fullmatch(fr'{KATAKANA}{{3,10}}', candidate)))
            people = [person] if person else credit_names(candidate)
            if people:
                names.extend(people)
                break
    group_name = re.search(r'[二三四五六2-9]人展\s+([^「』」]{1,65})', title)
    if group_name:
        participants = re.match(r'([㐀-鿿々]{2,6}(?:\s*[+/・×、と]\s*[㐀-鿿々]{2,6})+)', group_name[1])
        if participants:
            names.extend(credit_names(participants[1]))
    if YEAR.match(display_text(value)) or GROUP.search(title) or re.search(r'と|[×✕+]|\s+and\s+', title, re.I):
        for part in re.split(r'\s{2,}|[|｜]', GROUP.sub(' ', prefix)):
            names.extend(credit_names(part.strip()))
    for credited in re.findall(fr'({CJK}{{3,6}})\s*(?:氏を偲|を偲|画業\s*\d+年)', title):
        names.extend(credit_names(credited.removesuffix('氏')))
    location_credit = re.fullmatch(fr'{KATAKANA}{{3,10}}の({CJK}{{3,6}})', title)
    if location_credit:
        names.extend(credit_names(location_credit[1]))
    # Japanese personal names preceding an unquoted subtitle, as on many museum pages.
    foreign = re.match(fr'^({KATAKANA}{{2,10}}(?:[・=]{KATAKANA}{{2,11}}){{1,3}})\s', title)
    if foreign and (name := name_candidate(foreign[1])):
        names.append(name)
    return names


def exhibition_artist_names(members, official_text):
    names = {}
    titles = [title for row in members for title in
              [row.get('title_original'), *(ev.get('title') for ev in row.get('evidence', []))] if title]
    def add(found):
        for name in found:
            key = normalized(name)
            if len(names) < 3 and key not in names:
                names[key] = name
    is_group = any(GROUP.search(value) for value in [*titles, *official_text[:3]])
    for value in titles:
        found = title_names(value)
        title_credits = {normalized(name) for name in found}
        if not names or is_group or len(title_credits) > 1:
            add(found)
        is_group |= len(title_credits) > 1
    if not names or is_group:
        for value in official_text:
            line = display_text(value)
            for match in re.finditer(CREDIT.pattern.removeprefix('^'), line, re.I):
                # Extraction can collapse a credit heading and a following
                # bio into one paragraph. Retain just the credit list.
                tail = re.split(r'[。！？]|\s+[㐀-鿿々]{2,6}\s*[|｜〈《]', line[match.end():], maxsplit=1)[0]
                add(credit_names(tail, explicit=True))
            for pattern in (PERSON_ROLE, SUBJECT):
                for match in pattern.finditer(line):
                    add(credit_names(match[1]))
            if '《' in line:
                name = name_candidate(line.partition('《')[0].strip())
                if name:
                    add([name])
    return list(names.values()), is_group or len(names) > 1


class ArtistIndex:
    def __init__(self, entries):
        self.exact = defaultdict(list)
        self.absent = {}
        for artist in entries:
            if artist.get('qid'):
                for name in {artist['name'], *artist.get('aliases', [])}:
                    self.exact[normalized(name)].append(artist)
            elif artist.get('lookup_status') == 'no_wikidata':
                self.absent[normalized(artist['name'])] = artist

    def resolve(self, name):
        # Full-name equality also applies to aliases and short Latin mononyms.
        matches = {item['qid']: item for item in self.exact[normalized(name)]}
        if len(matches) == 1:
            return next(iter(matches.values()))
        return None if matches else self.absent.get(normalized(name))

    def score(self, members, official_text):
        names, group = exhibition_artist_names(members, official_text)
        if not names:
            return 0, [], 'unknown'
        people = []
        for name in names:
            entry = self.resolve(name)
            if entry and (not entry.get('qid') or all(p.get('qid') != entry['qid'] for p in people)):
                people.append(entry)
            elif not entry:
                people.append({'name': name, 'lookup_status': 'lookup_pending'})
        def points(artist):
            if artist.get('lookup_status') == 'no_wikidata':
                return 3
            n = artist.get('sitelinks', -1)
            return 20 if n >= 40 else 14 if n >= 15 else 8 if n >= 5 else 3 if n >= 0 else 0
        status = ('matched' if any(p.get('qid') for p in people) else
                  'lookup_pending' if any(p.get('lookup_status') == 'lookup_pending' for p in people)
                  else 'no_wikidata')
        return round(max(map(points, people)) * (0.8 if group else 1), 2), people, status
