"""Identify the people credited for an edition, then score the offline cache."""
import re
import unicodedata
from collections import defaultdict

from .exhibitions import normalized

CJK = r'[㐀-鿿々豈-﫿]'
KANA = r'[ぁ-ゖァ-ヺー]'
KATAKANA = r'[ァ-ヺー]'
LATIN_WORD = r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[’'.-][A-Za-zÀ-ÖØ-öø-ÿ]+)*"
VARIANTS = str.maketrans('髙麥鷗﨑邉邊濵彌', '高麦鴎崎辺辺浜弥')
ANNIVERSARY = r'(?:生誕|没後|歿後)\s*\d+\s*(?:周年|年)(?:記念)?'
TITLE_PREFIX = re.compile(
    r'^(?:\[[^\]]+\]|【[^】]+】|(?:特別企画|特別|特集|企画|新収蔵|巡回)(?:展覧会|展示|展)|'
    r'[^「『]{0,25}?開館\s*\d+周年記念|'+ANNIVERSARY+r')[\s:・「『]*'
)
SHOW_SUFFIX = re.compile(r'(?:大回顧展|回顧展|作品展|写真展|原画展|個展|展)(?=$|[\s「」:―—〜]|かもしれない)')
GROUP = re.compile(
    r'グループ展|合同展|[二三四五六2-9]人展|群展|group (?:show|exhibition)|[2-9一二三四五六七八九]名の(?:作家|アーティスト)',
    re.I,
)
ROLE = r'芸術家|銅版画家|版画家|書家|絵本作家|映像作家|映画監督|建築家|写真家|彫刻家|美術家|画家|作家|アーティスト'
CREDIT_LIST = re.compile(r'(?:(?:主な|主要な)?(?:出品|参加|招待|出展)(?:作家|アーティスト)|作家名|Artists?|Featuring)(?:\s*:\s*|\s+)', re.I)
GROUP_CREDIT = re.compile(
    r'本展(?:覧会)?(?:では|は).{0,70}?[2-9二三四五六七八九](?:名|人)の(?:アーティスト|作家|写真家|画家)'
    r'(?:[―—]{1,2}|[「:])([^。]{3,128}?)(?:[―—]{1,2}|」)(?:による|の作品|を紹介)'
)
PERSON_ROLE = re.compile(fr'(?:{ROLE})\s*(?:である|であった|・|:|の)?\s*(.{{2,55}}?)(?=氏|さん|による|の(?:作品|写真|絵画|個展|回顧展|展覧会)|\s*\(|[,、。])')
EXHIBITION_SUBJECT = re.compile(
    r'(?:^|[。！？])\s*(?:本展(?:覧会)?|この展覧会)(?:では|は)\s*([^、。！？]{2,50}?)'
    r'(?:の(?:作品|原画|絵画|写真|個展|回顧展)|による(?:作品|展覧会|展示|個展))'
)
LEADING_ROLE = re.compile(fr'^(?:(?:{ROLE})\s*(?:である|であった|・|:|の)?\s*)+')
CLAUSE = re.compile(r'[。！？]|\s+(?=[㐀-鿿々ぁ-ゖ]+\s+(?:\d{4}年|[|｜〈《]))')
TITLE_FIELD = re.compile(r'[「『:|―—–〜~]|\s+ー')
NAME_LIST = re.compile(r'\s+(?:and|&)\s+|[×✕+&、,/;]|(?<=[㐀-鿿々])・(?=[㐀-鿿々])', re.I)
CONNECTOR = re.compile(r'\s*と\s*')
NAME_TOKEN = re.compile(fr'{CJK}{{2,8}}|{KANA}{{3,10}}')
NON_PERSON = re.compile(
    r'学園|文庫|木彫|茶道具|のパリ$|美術館|博物館|記念館|大学|図書館|ギャラリー|コレクション|ミュージアム|所蔵|収蔵|館蔵|'
    r'研究|文化|歴史|アート|イラスト|アニメ|カメラ|モダン|デザイン|美術|芸術|写真|工芸|絵画|屏風|企画|'
    r'公募|開館|展示|展覧|記念|作家|風景|特集|作品|受賞|記録|常設|限定|世界|カレンダー|市民|映画|物語|古代|'
    r'現代|今昔|横断|入門|名品|創造|季節|巡礼|仏像|季刊|古典|博覧会|収集|特別|招待|上映|絵本|肖像|主義|ロードショー|番組|藩領|物産|宇宙人|'
    r'イベント|プログラム|留学生|宝物|その|人形劇|第[0-9一二三]|ニューウェーブ|チュートリアル|バザール|'
    r'を通じ|(?:[のをが]ひかり|しい[㐀-鿿々])$|^(?:[㐀-鿿々]の|[ぁ-ゖ]+の[㐀-鿿々])|(?:たち|展覧|誕生|の世界|のこれから|のすがた|ます|です|展|にのまれ|らす|寺|神社|大社|苑|館|期|民俗|派)$|'
    r'\b(?:mystery|art|gallery|museum|collection|exhibitions?|festival|design|workshop|project|photography|'
    r'open|studio|works|group|modern|contemporary|archive|edition|school|show|world|room|garden|biennale|barbizon|beyond|japan|new|voice|voices|anniversary|productions)\b', re.I,
)
NON_PERSON_NAMES = {
    '代表作', '新資料', '東洋', '西洋', '飛鳥', '思考', '太郎', '呉越国', '土佐藩', 'チャンネル', 'イン・レジデンス',
    'galaxy', 'チームラボ', 'fly to the moon', 'paper parade', 'home economics experiment', 'side core', 'assemble',
    'びっくり構図', '今はいつのこ', 'うのちょっ', '金銀雲母きら', 'ここから', 'ミステリー・オブ・ツタンカ',
    '解かれないまま', 'エコーズ・ビトゥイーン', '長崎のやきもの', '茶道具色々', 'さかなづくし', 'チーバくん', 'コレクションハイライト',
    'デュエット', '共時的星叢', '異国へのあこがれ', '禅とジブリ', '唐物誕生', '酒にのまれ',
    'マリメッコ', 'ジブリ', 'トーベ', 'ムーミン', '洋家具', '浮世絵', '版元', '職人', '師',
    'そして国芳', '根っこ', '書のこれから', '神々のすがた', '観潮楼歌会', '堺緞通', '茶碗百点',
    'ビナダム', 'information', 'beyond earth', 'ロビー', 'アーツ・アンド・クラフツ',
    '画家とモデル', 'ジャム・セッション', 'モデル', '揺らぐかたち', 'ドイツ', 'フランス', 'パリ',
    'テーマ', '大磯', 'neutral colors', 'ラビリンス', '触覚的感覚', 'ジャポニスム', 'bonbo stars', 'hamadaraka', 'nezu', 'inoli', '中国', '日本', 'おいしい', 'polaris', 'coupler', '未記載', '知られざる', 'ぐるぐる', 'ポップ', 'チャレンジ',
}


def display_text(value):
    return unicodedata.normalize('NFKC', value or '').strip().strip('「」『』')


def artist_key(name):
    return normalized(unicodedata.normalize('NFKC', name or '').translate(VARIANTS))


def name_candidate(value, explicit=False):
    name = value.strip(' \t「」『』【】[]*・,、©\ufe0e\ufe0f')
    if re.search(r'\([^)]*(?:チーム|ユニット|グループ|collective|プロジェクト)[^)]*\)$', name, re.I):
        return None
    name = re.sub(r'\s*\([^()]{1,28}\)$', '', name)
    name = re.sub(r'^(?:である|であった|そして)\s*', '', name).removesuffix('氏').strip()
    if not name or name.casefold() in NON_PERSON_NAMES or NON_PERSON.search(name):
        return None
    if re.fullmatch(fr'{LATIN_WORD}(?:\s+{LATIN_WORD}){{1,3}}', name):
        return name
    if explicit and len(name) >= 2 and re.fullmatch(LATIN_WORD, name):
        return name
    if re.fullmatch(fr'{CJK}{{1,3}}\s+{CJK}{{1,4}}', name):
        return name
    if re.fullmatch(fr'{CJK}{{2,8}}|{CJK}{{1,4}}[ぁ-ゖァ-ヺー]{{2,6}}|[ぁ-ゖ]{{2,5}}{CJK}{{1,4}}', name):
        return name
    if re.fullmatch(fr'{KATAKANA}{{2,10}}(?:[・=]{KATAKANA}{{2,11}}){{1,3}}', name):
        return name
    if explicit and re.fullmatch(fr'{KATAKANA}{{3,10}}|[ぁ-ゖ]{{4,8}}', name):
        return name
    return None


def credit_names(value, explicit=False):
    people = []
    for part in NAME_LIST.split(value):
        if name := name_candidate(part, explicit):
            people.append(name)
        else:
            people.extend(name for chunk in CONNECTOR.split(part)
                          if (name := name_candidate(chunk, explicit)))
    return people


def title_candidates(value):
    title = display_text(value)
    anniversary = bool(re.search(ANNIVERSARY, title))
    while prefix := TITLE_PREFIX.match(title):
        title = title[prefix.end():].strip('「『 ')
    title = title.lstrip('「『×〜~ ')
    # Sections after a quote or decorative separator can name an artist too,
    # for example in a bilingual title followed by an exhibition subtitle.
    field = TITLE_FIELD.split(title, maxsplit=1)[0].strip()
    field = LEADING_ROLE.sub('', field)
    if field != title and len(field) <= 55:
        yield from ((name, len(artist_key(name)) >= 3) for name in credit_names(field, explicit=True))
    # Keep a transliterated full name together even when followed by an
    # unquoted subtitle. A heading or surname alone cannot confirm it.
    for match in re.finditer(fr'(?:^|[\s「:―])({KATAKANA}{{2,10}}(?:[・=]{KATAKANA}{{2,11}}){{1,3}})(?=\s|[「:―]|$)', title):
        if name := name_candidate(match[1]):
            yield name, False
    for marked in re.finditer(fr'(?:^|\s)({CJK}{{2,8}})\s*[「『]', title):
        if name := name_candidate(marked[1]):
            yield name, True
    for suffix in SHOW_SUFFIX.finditer(title):
        before = re.sub(r'「[^」]*」|『[^』]*』', '', title[:suffix.start()]).rstrip()
        tail = re.split(r'[「『:|―—–〜~]', before)[-1]
        tail = LEADING_ROLE.sub('', tail).strip()
        words = tail.split()
        for phrase in (tail, ' '.join(words[-2:]), ' '.join(words[-1:])):
            names = credit_names(phrase, explicit=True)
            if names:
                yield from ((name, len(artist_key(name)) >= 3) for name in names)
                break
    if anniversary:
        for name in credit_names(field, explicit=True):
            # A thematic headline can surround the anniversary announcement.
            # An initial name still needs to be the whole field or a name
            # directly following the anniversary marker.
            if NAME_TOKEN.fullmatch(name) or name.isascii():
                yield name, True
    participants = re.search(r'[二三四五六2-9]人展\s+([^「』」]{1,65})', title)
    if participants:
        credit = re.match(fr'({CJK}{{2,8}}(?:\s*[+/・×、と]\s*{CJK}{{2,8}})+)', participants[1])
        if credit:
            yield from ((name, True) for name in credit_names(credit[1]))
    if 'と' in field or NAME_LIST.search(field):
        yield from ((name, False) for name in credit_names(field, explicit=True))
    for name in re.findall(fr'({CJK}{{2,8}}?)\s*(?:生誕\d+年|氏を偲|画業\s*\d+年)', title):
        if candidate := name_candidate(name):
            yield candidate, True
    # A full name separated from descriptive text is a lookup candidate.
    # It needs a human match or a separate explicit credit to earn points.
    # In a collection title the collection owner is contextual. The
    # names following it remain eligible as headline artists.
    searchable = re.sub(r'[^\s「」『』]{2,32}\s*コレクション', '', title)
    search_field = field if searchable == title else TITLE_FIELD.split(searchable, maxsplit=1)[0].strip()
    for value in (search_field, *re.split(r'[\s「」『』×+、:―〜]|(?<![ァ-ヺー])・|・(?![ァ-ヺー])', searchable)):
        value = LEADING_ROLE.sub('', value)
        if (NAME_TOKEN.fullmatch(value) or ' ' in value or '・' in value) and (name := name_candidate(value, True)):
            yield name, False
        # A name-like pattern with an internal の (e.g. a sumo ring
        # name) must not resolve to another person sharing its prefix.
        if re.match(fr'^{CJK}{{2}}の{CJK}(?:[と・、]|$)', value):
            continue
        for token in re.split(r'と|の', value):
            if (NAME_TOKEN.fullmatch(token) or '・' in token) and (name := name_candidate(token, True)):
                yield name, False


def exhibition_artist_candidates(members, official_text, corroborating_text=()):
    titles = dict.fromkeys(title for row in members for title in
                          [row.get('title_original'), *(ev.get('title') for ev in row.get('evidence', []))] if title)
    titled = {}
    def add(target, name, strong):
        key = artist_key(name)
        current = target.get(key)
        if not current or strong and not current[1]:
            target[key] = (name, strong)
    for title in titles:
        for name, strong in title_candidates(title):
            add(titled, name, strong)

    # A title can be abbreviated. Recover a complete credit only when a
    # biographical name with life dates is printed in the dedicated intro.
    # Neither Latin substrings nor uncorroborated aliases qualify.
    headline_tokens = {token for title in titles for token in re.split(
        r'没後|生誕|歿後|[との、\s「」『』:×―—〜・]', display_text(title)) if token}
    bio = re.compile(fr'({KATAKANA}{{2,10}}(?:[・=]{KATAKANA}{{2,11}}){{1,3}})\s*\((?:[A-Za-z .,/]+)?\d{{4}}[-~–—]')
    for paragraph in [*official_text, *corroborating_text][:6]:
        lead = display_text(paragraph)[:450]
        for match in re.finditer(fr'((?:[A-Z]\.\s*){{2,4}}({KATAKANA}{{2,12}}))\s*\(\d{{4}}[-~–—]\d{{4}}\)', lead):
            if any(match[2] + '展' in title for title in titles):
                add(titled, match[1], True)
        for match in bio.finditer(lead):
            parts = re.split('[・=]', match[1])
            if (match[1] in ' '.join(titles) or parts[-1] in headline_tokens
                    or parts[0] in headline_tokens and len(parts[0]) >= 3):
                if name := name_candidate(match[1]):
                    add(titled, name, True)
    credited = {}
    explicit_group = any(GROUP.search(title) for title in titles)
    for value in official_text:
        line = display_text(value)
        explicit_group |= bool(GROUP.search(line[:600]))
        for credit in CREDIT_LIST.finditer(line):
            tail = CLAUSE.split(line[credit.end():], maxsplit=1)[0]
            names = credit_names(tail, explicit=True)
            explicit_group |= len(names) > 1
            for name in names:
                add(credited, name, True)
        for subject in EXHIBITION_SUBJECT.finditer(line):
            if name := name_candidate(subject[1]):
                add(credited, name, True)
        for credit in PERSON_ROLE.finditer(line):
            if name := name_candidate(credit[1], explicit=True):
                # A role in prose only establishes a subject if this
                # person is also named by this edition's title.
                if artist_key(name) in titled:
                    add(titled, name, True)
    # A dated personal credit corroborates a name already extracted
    # from the headline, even when no artist role precedes the name.
    for paragraph in [*official_text, *corroborating_text][:5]:
        line = display_text(paragraph)
        for name, strong in list(titled.values()):
            if not strong and re.fullmatch(fr'{CJK}{{3,5}}', name) and re.search(
                    r'(?<![㐀-鿿々])' + re.escape(name) + r'\s*\(\d{4}(?:年生まれ|年生|[-~–—]\d{4})\)', line):
                add(titled, name, True)
    # A list of surnames is not a single foreign name. Require the
    # corresponding full names in a sentence about this show's works.
    for paragraph in [*official_text, *corroborating_text][:6]:
        for sentence in display_text(paragraph).split('。'):
            if not re.search(r'本展.{0,190}作品を中心に', sentence):
                continue
            names = re.findall(fr'{KATAKANA}{{2,10}}・{KATAKANA}{{2,10}}', sentence)
            names = [name for name in names if name.split('・')[-1] in headline_tokens and name_candidate(name)]
            if len(set(names)) >= 2:
                explicit_group = True
                for name in names:
                    add(credited, name, True)
    # A closed, explicitly numbered list attributed to this edition is
    # stronger than incidental mentions of artists in surrounding prose.
    for paragraph in [*official_text, *corroborating_text]:
        for listed in GROUP_CREDIT.finditer(display_text(paragraph)):
            names = credit_names(listed[1], explicit=True)
            if len(names) > 1:
                explicit_group = True
                for name in names:
                    add(credited, name, True)
    for line in corroborating_text:
        for credit in PERSON_ROLE.finditer(display_text(line)):
            if (name := name_candidate(credit[1], explicit=True)) and artist_key(name) in titled:
                add(titled, name, True)

    if credited:
        for name, strong in credited.values():
            add(titled, name, strong)
    ordered = [*credited.values(), *(entry for key,entry in titled.items() if key not in credited)]
    return ordered, explicit_group


class ArtistIndex:
    def __init__(self, entries):
        self.exact = defaultdict(list)
        self.absent = {}
        for artist in entries:
            if artist.get('qid'):
                for name in {artist['name'], *artist.get('aliases', [])}:
                    self.exact[artist_key(name)].append(artist)
            elif artist.get('lookup_status') == 'no_wikidata':
                self.absent[artist_key(artist['name'])] = artist

    def resolve(self, name, strong):
        key = artist_key(name)
        matches = {item['qid']: item for item in self.exact[key]}
        if len(matches) == 1:
            return next(iter(matches.values()))
        if strong and not matches:
            return self.absent.get(key)
        return None

    def score(self, members, official_text, corroborating_text=()):
        candidates, group = exhibition_artist_candidates(members, official_text, corroborating_text)
        people = []
        seen = set()
        unverified = False
        for name, strong in candidates:
            entry = self.resolve(name, strong)
            if not entry:
                unverified |= strong
                continue
            if years := entry.get('life_years'):
                # For homonyms disambiguated using dates, never reuse an
                # identity on another exhibition without the same credit.
                pattern = re.escape(name) + rf'\s*\({years[0]}[-~–—]{years[1]}\)'
                if not any(re.search(pattern, display_text(p)) for p in [*official_text, *corroborating_text]):
                    unverified = True
                    continue
            identity = entry.get('qid') or artist_key(name)
            if identity in seen:
                continue
            people.append({**entry, 'name':name})
            seen.add(identity)
            if len(people) == (3 if group else 1):
                break
        if not people:
            return 0, [], 'lookup_pending' if unverified else 'unknown'

        def points(artist):
            if artist.get('lookup_status') == 'no_wikidata':
                return 3
            n = artist['sitelinks']
            return 20 if n >= 40 else 14 if n >= 15 else 8 if n >= 5 else 3

        status = 'matched' if any(p.get('qid') for p in people) else 'no_wikidata'
        return round(max(map(points, people)) * (0.8 if group else 1), 2), people, status
