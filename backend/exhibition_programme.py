"""Attribute public evidence to this edition only. No network or title-specific bonuses."""
import re
import unicodedata

from .exhibition_signals import COMPILATION, PROMOTION
from .exhibitions import normalized

CONTEXT = re.compile(r'本展|本企画|今回|この展覧会|本展示|本特集|出品|展示|展観')
COUNT = re.compile(r'(?<![\d.,])(?:約|およそ|全)?\s*(\d{1,3},\d{3}|\d{1,5})\s*(?:余|あまり)?\s*(?:点|作品|件)')
PAST = re.compile(
    r'当時|前回|昨年の|かつて|前年度|発見され|展示されていた|所蔵総数|収蔵総数|'
    r'\d{4}年に(?:初公開|初出品|初来日)(?:し|され)|'
    r'開催された|(?:展示|公開|出品|紹介)(?:した|された|していた)|(?:開催|出品|展示)しません'
)
# A numerical reference to a collection or components of one work isn't
# evidence for the number of works on view.
INVENTORY = re.compile(
    r'^(?:以上|余り|余|あまり|ほど)?(?:からなる|から成る|一組|の連作|のシリーズ|で構成され|で構成した|を組み合わせ|を所蔵|を収蔵|'
    r'を保有|を制作|のうち|の中から|のなかから|から選|に及ぶ所蔵|もの所蔵|の(?:所蔵|収蔵)|組|セット)'
)
DISPLAY = re.compile(r'展示|出品|展観|公開|紹介|披露|集結|一堂|集め|並び|会する|お見せ|通して|構成する展覧会|を加え.{0,35}空間')
NEGATIVE = re.compile(r'(?:公開|出品|展示|来日)(?:しない|されない|されません|しません|を見送|中止|取りやめ)|非出品')
# The same underlying signal may appear in multiple sentences or outlets.
# Keep one representative per key, with the strongest supported claim.
RULES = (
    ('scope', 8, '首次或时隔多年举行大型个展或回顾展。',
     r'(?:本展(?:覧会)?|この展覧会)[はが].{0,145}?(?:初の|\d+年ぶり(?:の|となる))'
     r'.{0,30}?大規模.{0,15}?(?:個展|回顧展|展)(?:です|となり|となる|であり|を開催)'),
    ('scope', 6, '本届为大型回顾展或大型个展。',
     r'(?:本展(?:覧会)?|この展覧会)[はが].{0,145}?(?:大回顧展|大規模.{0,15}?(?:回顧展|個展))(?:です|となり|となる|であり|を開催)'),
    ('scope', 8, '本届跨越多个创作时期，系统回顾创作历程。',
     r'初期.{0,65}(?:晩年|最新作|現在)|(?:画業|活動|創作|生涯|全貌).{0,26}(?:振り返|たど|一望|展観|紹介|迫る)'),
    ('structure', 6, '展览通过作品和档案或分章组织主题。',
     r'(?:作品|原画).{0,38}(?:資料|史料)|(?:資料|史料).{0,38}(?:作品|原画)|'
     r'\d+つの(?:章|テーマ)|第[1-9]章.{0,25}第[2-9]章|章で併置|章で構成|(?:明治|昭和|平安|江戸)から.{0,15}まで'),
    ('collaboration', 7, '有共同策展或机构合作依据。', r'共同(?:企画|開催|主催|キュレーション)|国際共同|ゲストキュレーターに迎え'),
    ('research', 6, '本届围绕明确主题组织跨媒介对照或研究创作过程。',
     r'(?:テーマに|テーマ.{0,60}基づい(?:て)?).{0,18}(?:絵画|写真|彫刻|映像|工芸|美術作品)(?:から|[・、]).{0,18}(?:写真|版画|工芸|映像|彫刻|映画)|'
     r'本展で.{0,100}(?:プロセス|制作過程|創作過程|変遷)に(?:着目|焦点)|'
     r'本展で.{0,100}(?:異なる|複数の).{0,30}(?:時代|文化|表現).{0,26}(?:比較|対話|交差)|'
     r'本展で.{0,80}作品.{0,30}(?:併置|対比).{0,12}対話'),
    ('loan', 7, '机构集中借展或外部藏品出展。',
     r'借り受け|借用作品|他館からの借用|(?:美術館|博物館)(?:の|蔵|収蔵の|所蔵の)?(?:膨大な)?(?:所蔵品|コレクション)(?:の中)?から|'
     r'(?:美術館|博物館)(?:より|から).{0,45}(?:借|集め|集結)|'
     r'(?:美術館|博物館).{0,80}(?:全国|国内外|海外|各地|個人)の?.{0,12}コレクションから'),
    ('heritage', 8, '本届展出国宝或指定重要文化财。',
     r'(?:国宝|重要文化財).{0,75}(?:公開|出品|展示|紹介)|(?:公開|出品|展示|紹介).{0,45}(?:国宝|重要文化財)'),
    ('commission', 6, '为本展或特定场地创作的委托作品。',
     r'本展のために.{0,35}(?:制作|描き下ろ|書き下ろ)|新規委嘱|新作コミッション|サイトスペシフィックな新作'),
    ('debut', 10, '明确指向本展作品的首次赴日或日本首次公开。',
     r'(?:初来日|日本初公開|日本初出品|初めて日本で公開).{0,42}(?:《|作品|原画|絵画|名品|彫刻|点)|'
     r'(?:》|作品|原画|絵画|名品|彫刻).{0,25}(?:初来日|日本初公開|日本初出品)'),
    ('debut', 6, '有作品首次公开或首次出展。', r'初公開|初出品'),
    ('access', 8, '通常不公开的作品本次展出。',
     r'(?:通常非公開|門外不出|普段は公開されない).{0,60}(?:公開|展示|出品|一堂)'),
    ('return', 8, '时隔十年以上再次公开或赴日。',
     r'\d{2,3}年ぶり(?:の|に|となる)?(?:来日|一般公開|公開|出品|展示|里帰り)'),
    ('return', 6, '在日本首次系统展出或时隔多年再办展。',
     r'規模で紹介.{0,28}国内(?:の美術館)?では初|'
     r'日本(?:で|では|の)?初.{0,20}(?:回顧|大規模|本格)|\d{2,3}年ぶり.{0,14}(?:回顧展|個展|展覧会)'),
)
PATTERNS = [(key, points, reason, re.compile(pattern)) for key, points, reason, pattern in RULES]
RARITY = {'debut', 'access', 'return', 'commission'}


def work_count(text):
    """Return only counts with local, current-display evidence."""
    if PAST.search(text) or NEGATIVE.search(text):
        return 0
    counts = []
    for match in COUNT.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        if re.search(r'(?:》|〉|シリーズ|連作)(?:の|計|全|\s)*$', before):
            continue
        if INVENTORY.search(after) or re.search(r'(?:所蔵|収蔵|保有|制作)(?:総数|数|する|の)?\s*$', before):
            continue
        if re.search(r'(?:応募|入選|販売|発見|焼失|被災|所蔵する|収蔵する)', before[-22:] + after[:18]):
            continue
        if not CONTEXT.search(text) and not re.search(r'作品|原画|絵画|彫刻|美術品|名品|工芸|写真|資料|所蔵品', text):
            continue
        if DISPLAY.search(after[:70]) or re.search(r'(?:出品|展示)(?:作品|点数|総数|数)?(?:は|が|約|:|計|全|\s)*$', before):
            counts.append(int(match[1].replace(',', '')))
    return max(counts, default=0)


def sentences(intro):
    lines = intro.get('paragraphs', [])[:14]
    if intro.get('compilation') or not lines:
        return
    header = unicodedata.normalize('NFKC', lines[0])
    if (COMPILATION.search(header[:120]) or PROMOTION.search(header[:120])
            or len(re.findall(r'会期\s*[:：]', '\n'.join(lines))) > 1):
        return
    for line in lines:
        for part in re.split(r'(?<=[。！？])|[\r\n]+', line):
            quote = part.strip()
            text = unicodedata.normalize('NFKC', quote)
            if not quote or len(text) > 450 or NEGATIVE.search(text):
                continue
            yield quote, text


def programme_evidence(intros, venues=()):
    choices = {}
    hosts = {normalized(venue) for venue in venues if venue}

    def offer(key, points, reason, quote, url):
        if key not in choices or choices[key]['points'] < points:
            choices[key] = dict(kind=key, points=points, reason=reason, quote=quote, url=url)

    count_found = False
    for intro in intros:
        # First source with a valid count wins (museum, dedicated listing,
        # then press). Never replace the museum's number with a larger one.
        has_count = count_found
        for quote, text in sentences(intro):
            url = intro['url']
            contextual = CONTEXT.search(text)
            if contextual and len(quote) >= 36 and DISPLAY.search(text) and not PAST.search(text):
                offer('description', 2, '正文说明本届展览内容。', quote, url)
            if PAST.search(text):
                continue
            n = work_count(text)
            if n and not has_count:
                count_found = True
            if n >= 20 and not has_count:
                offer('quantity', 5 if n >= 100 else 4 if n >= 50 else 2,
                      f'本届明确展出的作品或资料约 {n} 件。', quote, url)
            for key, points, reason, pattern in PATTERNS:
                if not contextual and key not in RARITY and not n:
                    continue
                if key == 'debut' and not (contextual or n or re.search(r'《|》|作品|原画|絵画|彫刻|名品', text)):
                    continue
                if key == 'loan':
                    owner = re.search(r'([ァ-ヶー一-龥々]{2,20}(?:美術館|博物館))(?:の|収蔵の|所蔵の)?(?:膨大な)?(?:所蔵品|コレクション)', text)
                    if owner and any(normalized(owner[1]) in host for host in hosts):
                        continue
                if not pattern.search(text):
                    continue
                offer(key, points, reason, quote, url)
    # One claim about the same large retrospective after a hiatus is
    # either curatorial scope or rarity. One debut of a commissioned work
    # likewise doesn't amount to two independent viewing opportunities.
    for left, right in [('scope', 'return'), ('commission', 'debut')]:
        if left in choices and right in choices and choices[left]['quote'] == choices[right]['quote']:
            weaker = right if choices[left]['points'] >= choices[right]['points'] else left
            del choices[weaker]
    return list(choices.values())
