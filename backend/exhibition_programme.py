"""Attribute public evidence to this edition only. No network or title-specific bonuses."""
import re
import unicodedata

from .exhibition_signals import COMPILATION, PROMOTION
from .exhibitions import normalized

CONTEXT = re.compile(r'本展|本企画|今回|この展覧会|本展示|本特集|このたび|この機会に|会場では|出品|展示|展観|一堂に会|来日する|来日が決定|展覧会となる今回')
COUNT = re.compile(r'(?<![\d.,])(?:約|およそ|全)?\s*(\d{1,3},\d{3}|\d{1,5})\s*(?:余|あまり)?\s*(?:点|作品|件)')
PAST = re.compile(
    r'前回|昨年の|かつて|前年度|発見され|展示されていた|所蔵総数|収蔵総数|'
    r'\d{4}年に(?:初公開|初出品|初来日)(?:し|され)|'
    r'開催された|(?:展示|公開|出品|紹介)(?:した|された|していた)|(?:開催|出品|展示)しません'
)
# A numerical reference to a collection or components of one work isn't
# evidence for the number of works on view.
INVENTORY = re.compile(
    r'^(?:以上|余り|余|あまり|ほど)?(?:からなる|から成る|一組|の連作|のシリーズ|で構成され|で構成した|を組み合わせ|を所蔵|を収蔵|'
    r'を保有|を制作|のうち|の中から|のなかから|から選|に及ぶ所蔵|もの所蔵|の(?:所蔵|収蔵)|組|セット)'
)
DISPLAY = re.compile(r'展示|出品|展観|公開|紹介|披露|集結|一堂|集め|並び|会する|お見せ|通して|構成する展覧会|来日する|来日が決定|を加え.{0,35}空間')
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
     r'(?:本展|今回).{0,125}(?:過去最大規模|最大規模|初めての本格的な)(?:の|となる)?(?:回顧展|個展)|'
     r'デビュー前.{0,65}(?:全て|すべて)紹介|'
     r'初期.{0,65}(?:晩年|最新作|現在|円熟期)|(?:画業|活動|創作|生涯|全貌).{0,26}(?:振り返|たど|一望|展観|紹介|迫る|展望)'),
    ('structure', 6, '通过作品与档案、分章或分期对照组织主题。',
     r'(?:絵本原画|原画).{0,40}(?:構想段階|ダミーブック)|制作過程を伝える資料|'
     r'作品.{0,22}番組映像を同時に|'
     r'(?:スケッチ|ドローイング|習作|下絵|デッサン).{0,64}(?:原画|完成作|完成品|本画|資料)|'
     r'(?:明治|江戸|大正|昭和|平安|鎌倉|室町)(?:[・、](?:江戸|大正|昭和|平成|鎌倉|室町|明治)){2,}の各時代|'
     r'(?:《[^》]{1,35}》|作品|原画).{0,38}(?:資料|史料)|(?:資料|史料).{0,38}(?:作品|原画)|'
     r'\d+つの(?:章|テーマ)|第[1-9]章.{0,25}第[2-9]章|章で併置|章で構成|(?:明治|昭和|平安|江戸)から.{0,15}まで'),
    ('collaboration', 7, '有共同策展、专家监修或机构合作依据。', r'監修に.{0,28}(?:研究者|学芸員|美術史家).{0,18}を(?:お)?迎え|'
     r'(?:美術史家|研究者|学芸員|キュレーター).{2,36}(?:監修のもと|監修を受け|を監修に迎え)|'
     r'(?:美術館|博物館|財団|コレクション)の(?:全面)?協力(?:のもと|を得)|共同(?:企画|開催|主催|キュレーション)|国際共同|ゲストキュレーターに迎え'),
    ('research', 6, '本届有专题研究、创作过程分析或跨媒介对照。',
     r'編集手法を展示空間へ.{0,58}資料を.{0,22}組み合わせ|'
     r'(?:在学中|留学中|創作当時|制作当時)の(?:資料|史料)から.{0,20}(?:たど|辿|ひもと|検証)|'
     r'リサーチをもとに制作する.{0,28}(?:映像|彫刻|写真|インスタレーション).{0,45}考察|'
     r'(?:アーティスト・イン・)?レジデンスを経て.{0,46}リサーチを行い.{0,28}成果|'
     r'(?:本展|今回).{0,95}(?:制作の背景が異なる|共通点と相違点を).{0,110}(?:対話|見比べ)|'
     r'(?:国内外|日本と海外).{0,20}現代作家.{0,70}問い直|'
     r'(?:本展|展観).{0,100}(?:日本の芸術家との関係|創造の背景|表現の変遷).{0,16}(?:焦点|迫る|検証)|'
     r'(?:資料|史料|書簡|日記).{0,25}(?:活用|検証|読み解|もとに).{0,35}(?:分析|再考|検証|考察|解明|再構成)|'
     r'(?:作品|原画|絵画|彫刻)を「[^」]{1,25}」をキーワードに(?:展観|比較|対比)|'
     r'(?:テーマに|テーマ.{0,60}基づい(?:て)?).{0,18}(?:絵画|写真|彫刻|映像|工芸|美術作品)(?:から|[・、]).{0,18}(?:写真|版画|工芸|映像|彫刻|映画)|'
     r'本展で.{0,100}(?:プロセス|制作過程|創作過程|変遷)に(?:着目|焦点)|'
     r'本展で.{0,100}(?:異なる|複数の).{0,30}(?:時代|文化|表現).{0,26}(?:比較|対話|交差)|'
     r'本展で.{0,80}作品.{0,30}(?:併置|対比).{0,12}対話'),
    ('loan', 7, '机构集中借展或外部藏品出展。',
     r'作品をお借りし|(?:在住の|収集家の).{2,45}氏のコレクション(?:の名品|より|から)|'
     r'(?:美術館|博物館|人形館|記念館)(?:の)?コレクションの(?:なか|中)から.{0,62}(?:選りすぐ|展示|出品)|'
     r'(?:美術館|博物館|工芸館|カレッジ)(?:の)?所蔵(?:作品|の).{0,26}(?:を中心に|が来日|の来日|を借り|が一堂に|の大規模な公開|名品群?.{0,32}(?:展覧会|精選|厳選))|'
     r'(?:美術館|博物館)が収集してきた.{0,14}コレクションから.{0,80}来日|'
     r'借り受け|借用作品|他館からの借用|(?:美術館|博物館)(?:の|蔵|収蔵の|所蔵の)?(?:膨大な)?(?:所蔵品|コレクション)(?:の中)?から|'
     r'(?:美術館|博物館)(?:より|から).{0,45}(?:借|集め|集結)|'
     r'(?:美術館|博物館).{0,80}(?:全国|国内外|海外|各地|個人)の?.{0,12}コレクションから'),
    ('heritage', 8, '本届展出国宝或指定重要文化财。',
     r'(?:国宝|重要文化財).{0,140}(?:公開|出品|展示|紹介)|(?:公開|出品|展示|紹介).{0,45}(?:国宝|重要文化財)'),
    ('key_work', 6, '正文点名本届展出的代表作或完整系列。',
     r'《[^》]{1,48}》をはじめ、.{0,52}作品を(?:とお|通)して.{0,40}(?:紹介|展観)|'
     r'(?:代表作|傑作|最重要作|最高傑作|出世作|ライフワーク)(?:の一つ|となる|である|として知られる|の)?[「《『][^」》』]{1,48}[」》』].{0,110}(?:公開|出品|展示|一堂|紹介|集結)|'
     r'(?:コレクション|連作|シリーズ)(?:をすべて|を全て|の全点を)(?:展示|展観|出品|公開)|'
     r'『[^』]{1,40}』全[1-9]\d+点.{0,75}(?:公開|展示)|'
     r'《[^》]{1,50}》(?:の)?全点(?:を|の)(?:公開|展示|出品)'),
    ('commission', 6, '本展或特定场地的新作、驻地成果或重新构成的装置。',
     r'屋外彫刻《[^》]+》を移動し、再構成|'
     r'レジデンスを経て.{0,52}成果.{0,32}新作を発表|本展のために.{0,35}(?:制作|描き下ろ|書き下ろ)|新規委嘱|新作コミッション|サイトスペシフィックな新作'),
    ('debut', 10, '明确指向本展作品的首次赴日或日本首次公开。',
     r'(?:半数以上|過半数|全点)が日本初(?:公開|出品)|'
     r'(?:初来日|日本初公開|日本初出品|初めて日本で公開).{0,42}(?:《|作品|原画|絵画|名品|彫刻|点)|'
     r'(?:》|作品|原画|絵画|名品|彫刻).{0,25}(?:初来日|日本初公開|日本初出品)'),
    ('debut', 6, '有作品首次公开或首次出展。', r'初公開|初出品|初めて一堂に公開|全点の展示は初の試み|初めて全点を(?:展示|公開)'),
    ('access', 8, '通常不公开的作品本次展出。',
     r'(?:通常非公開|門外不出|普段は公開されない).{0,60}(?:公開|展示|出品|一堂)'),
    ('return', 8, '时隔十年以上再次公开或赴日。',
     r'(?:全点|すべて).{0,16}(?:陳列|展示|公開)するのは.{0,12}\d{2,3}年ぶり|'
     r'\d{2,3}年ぶり(?:の|に|となる|[ァ-ヺー]{2,10}から)?(?:来日|一般公開|公開|出品|展示|里帰り)'),
    ('return', 6, '首次在日本或该类机构办展，或相隔多年再办展。',
     r'(?:公立美術館|国内美術館|国内の美術館)(?:では|で)?初の.{1,26}個展|'
     r'(?:美術館|博物館|アーカイブ)は.{2,35}をめぐる初の展覧会を開催|'
     r'規模で紹介.{0,28}国内(?:の美術館)?では初|'
     r'日本(?:で|では|の)?初.{0,20}(?:回顧|大規模|本格)|\d{2,3}年ぶり.{0,14}(?:回顧展|個展|展覧会)'),
)
MEDIA = re.compile(r'油彩|油絵|水彩|素描|パステル|ドローイング|版画|日本画|テキスタイル|彫刻|写真|映像|陶芸|装丁画|原画|工芸|インスタレーション')
PATTERNS = [(key, points, reason, re.compile(pattern)) for key, points, reason, pattern in RULES]
RARITY = {'debut', 'access', 'return', 'commission'}


def work_count(text):
    """Return only counts with local, current-display evidence."""
    if PAST.search(text) or NEGATIVE.search(text) or '当時' in text:
        return 0
    counts = []
    for match in COUNT.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        if re.search(r'(?:》|〉|シリーズ|連作)(?:の|計|全|\s)*$', before):
            continue
        if re.search(r'^.{0,18}(?:を手がけ|を手掛け|を描いた|を生み出し|を残し)', after):
            continue
        if INVENTORY.search(after) or re.search(r'(?:所蔵|収蔵|保有|制作)(?:総数|数|する|の)?\s*$', before):
            continue
        if re.search(r'(?:応募|入選|販売|発見|焼失|被災|所蔵する|収蔵する)', before[-22:] + after[:18]):
            continue
        if not CONTEXT.search(text) and not re.search(r'作品|原画|絵画|彫刻|美術品|名品|工芸|写真|資料|所蔵品', text):
            continue
        if (re.search(r'本展で(?:紹介|展示)するのは.{0,45}$', before) and '作品' in after[:12]
                or CONTEXT.search(text) and re.search(r'^(?:の作品)?により.{0,75}(?:問い直|たど|辿|振り返|探り|迫り|迫る)', after)
                or CONTEXT.search(text) and re.search(r'^(?:の)?(?:絵画|作品|資料|写真|原画).{0,105}振り返', after)
                or DISPLAY.search(after[:70]) or re.search(r'(?:出品|展示)(?:作品|点数|総数|数)?(?:は|が|約|:|計|全|\s)*$', before)):
            counts.append(int(match[1].replace(',', '')))
    return max(counts, default=0)


def sentences(intro):
    lines = intro.get('paragraphs', [])[:32]
    if intro.get('compilation') or not lines:
        return
    header = unicodedata.normalize('NFKC', lines[0])
    if (COMPILATION.search(header[:120]) or PROMOTION.search(header[:120])
            or len(re.findall(r'会期\s*[:：]', '\n'.join(lines))) > 1):
        return
    for line in lines:
        if re.match(r'^\s*(?:関連イベント|関連プログラム|同時開催|その他の展覧会|あわせて読みたい)', line):
            break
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
            contextual = CONTEXT.search(text) or re.search(
                r'《[^》]{1,48}》をはじめ、.{0,52}作品を|屋外彫刻《[^》]+》を移動し、再構成|リサーチをもとに制作する|展覧会です|美術作品と番組映像を同時に|画業を初期から晩年まで紹介|資料を活用して.{0,12}分析|(?:代表作|最重要作|傑作)《.+》.{0,95}公開', text)
            if (contextual and len(quote) >= 36 and DISPLAY.search(text) and not PAST.search(text)
                    and not re.search(r'足を運|行ってき|見てきま|鑑賞してき', text)):
                offer('description', 2, '正文说明本届展览内容。', quote, url)
            if PAST.search(text) or '当時' in text and not re.search('本展|今回', text):
                continue
            n = work_count(text)
            if n and not has_count:
                count_found = True
            if n >= 20 and not has_count:
                offer('quantity', 5 if n >= 100 else 4 if n >= 50 else 2,
                      f'本届明确展出的作品或资料约 {n} 件。', quote, url)
            # A focused cross-media survey has to name distinct media
            # and an explicit curatorial purpose, not just list materials.
            if (contextual and len(set(MEDIA.findall(text))) >= 3
                    and re.search(r'画業|変遷|全貌|再評価|軌跡|問い直|表現の広がり|創作の歩み', text)
                    and DISPLAY.search(text)):
                offer('structure', 6, '通过至少三种媒介梳理创作历程。', quote, url)
            for key, points, reason, pattern in PATTERNS:
                if not contextual and key not in RARITY and not n:
                    continue
                if key == 'debut' and not (contextual or n or re.search(r'《|》|作品|原画|絵画|彫刻|名品|(?:半数以上|過半数|全点)が日本初', text)):
                    continue
                if not pattern.search(text):
                    continue
                if key in {'loan', 'collaboration'} and re.search(r'(?:美術館|博物館)の(?:全面)?協力', text):
                    if any(host + 'の協力' in normalized(text) or host + 'の全面協力' in normalized(text) for host in hosts):
                        continue
                if key == 'loan':
                    if re.search(r'当館(?:の|が)|自館(?:の|が)', text) and not re.search(r'借り受け|他館から', text):
                        continue
                    owner = re.search(r'([ァ-ヶー一-龥々]{1,24}(?:美術館|博物館|工芸館|カレッジ|人形館|記念館))(?:の|収蔵の|所蔵の|が収集してきた)?(?:膨大な)?(?:所蔵品|所蔵作品|所蔵の|コレクション)', text)
                    if owner and any(normalized(owner[1]) in host or host in normalized(owner[1]) for host in hosts):
                        continue
                offer(key, points, reason, quote, url)
    # One claim about the same large retrospective after a hiatus is
    # either curatorial scope or rarity. One debut of a commissioned work
    # likewise doesn't amount to two independent viewing opportunities.
    for left, right in [('scope', 'return'), ('commission', 'debut'), ('loan', 'collaboration')]:
        if left in choices and right in choices and choices[left]['quote'] == choices[right]['quote']:
            if left == 'loan' and re.search(r'共同|監修|キュレーター', choices[right]['quote']):
                continue
            weaker = right if choices[left]['points'] >= choices[right]['points'] else left
            del choices[weaker]
    return list(choices.values())
