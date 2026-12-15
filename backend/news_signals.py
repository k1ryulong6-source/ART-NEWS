"""Identify the action in a headline, independently of publisher or translation status."""
import re
import unicodedata

# Only group announcements that identify a specific development. A shared
# festival name does not make criticism, interviews and follow-ups duplicates.
TOPICS = (
    ('art', 'turner', r'turner[ -](?:prize|preis)|透纳奖|透納獎|ターナー賞'),
    ('film', 'globes', r'golden globes?|globos de oro|金球[奖獎]|ゴールデングローブ'),
    ('film', 'sundance', r'sundance|圣丹斯|圣丹丝|サンダンス'),
    ('film', 'berlinale', r'berlinale|berlin (?:international )?film festival|柏林(?:国际)?电影节|ベルリン国際映画祭'),
    ('film', 'cannes', r'\bcannes\b|戛纳|カンヌ'),
    ('film', 'oscars', r'\boscars?\b|academy awards?|奥斯卡|アカデミー賞'),
    ('photography', 'world-press-photo', r'world press photo|荷赛奖|世界報道写真'),
    ('photography', 'sony-photo', r'sony world photography awards?|索尼世界摄影|ソニーワールドフォトグラフィー'),
)
TOPICS = tuple((desk, topic, re.compile(pattern)) for desk, topic, pattern in TOPICS)
ANGLES = re.compile(
    r'\b(?:review|recap|interview|opinion|explained|analysis|why|how|predictions?|odds|snub\w*|'
    r'critic|controversy|react\w*|break down|withdraw\w*|protest\w*|eligibility|'
    r'guide|rumou?rs?|questionnaire|watch|trailer|breakdown)\b|专访|预测|评论|撤回|辞退|インタビュー|[?？]'
)
JURY = re.compile(r'\bjur(?:y|ies|ors?)\b|评委|審査員|評審')
WIN = re.compile(r'\b(?:wins?|won|awarded to|goes to|gewinnt|gewinnen|gana|remporte)\b|'
                 r'\b(?:winners?|ganadores) (?:announced|revealed|list)|荣获|获颁|获得|受賞(?:者|作|した|する)')
NOMINATIONS = re.compile(
    r'(?:nomination[s]?|nominees) (?:announced|revealed|list|unveiled)|'
    r'(?:announces?|unveils?|reveals?|all|full list of|complete list of) .{0,48}(?:nominees|nominations)|'
    r'(?:nominations|nominees)[:：].{0,20}(?:list|full)|lista (?:completa )?de nominados|todas las nominaciones|'
    r'(?:提名名单|入围名单|ノミネート).{0,8}(?:公布|出炉|発表)|公布.{0,12}提名'
)
LINEUP = re.compile(
    r'\b(?:line[ -]?up|first titles|official selection|competition slate|feature film and episodic program)\b|'
    r'(?:announc\w*|unveils?|reveals?).{0,35}(?:short film|new frontier) program|'
    r'(?:公布|発表).{0,18}(?:片单|阵容|ラインナップ)|(?:片单|ラインナップ).{0,18}(?:公布|出炉|発表)'
)
WINNER_BIO = re.compile(
    r'(?:cannes|berlinale|oscar|turner prize|golden globe|sundance)(?: film festival)?(?: award)?[ -]winner\b|'
    r'(?:cannes|berlinale|oscar)[ -]winning\b'
)
PROGRAMME_CHANGE = re.compile(r'\b(?:add(?:s|ed|itions?)?|expands?|more titles|additional|replaces?|removed|cancels?)\b')
FULL_RESULT = re.compile(r'\b(?:winners list|list of winners|winners announced|all the winners|ganadores)\b|获奖名单|受賞者発表')
# Do not treat "Award jury announced" or "takes command of awards season"
# as a prize winner. Other editorial labels still apply.
NOT_RESULT = re.compile(r'awards? season|takes? (?:command|aim|part)|\bwon[’\x27]t\b|'
                        r'(?:jury|jurors?|shortlist|nominees|nominations) (?:announced|unveiled)|评委公布')
REOPEN_PLAN = re.compile(r'\breopen\w* (?:a |the )?(?:previously )?(?:shuttered|closed)\b')


def development(row):
    title = unicodedata.normalize('NFKC', row.get('title_original') or row.get('title_zh') or '').casefold()
    if row.get('kind') in ('interview', 'industry_buzz', 'review') or ANGLES.search(title):
        return None
    topics = [name for desk, name, pattern in TOPICS if desk == row.get('channel') and pattern.search(title)]
    if len(topics) != 1:
        return None
    topic = topics[0]
    if JURY.search(title) or WINNER_BIO.search(title) or (NOT_RESULT.search(title) and not NOMINATIONS.search(title)):
        return None
    if topic in ('globes', 'oscars') and NOMINATIONS.search(title):
        action = 'nominations'
    elif topic in ('cannes', 'sundance', 'berlinale') and LINEUP.search(title):
        if PROGRAMME_CHANGE.search(title) or re.search(r'critics[’\x27] week|directors[’\x27] fortnight|market|classics|sidebar|parallel section|副单元', title):
            return None
        if re.search(r'xr|next wave|midnight|documentary competition|international competition|panorama|generation|forum|encounters',title):
            if not re.search(r'feature film and episodic|full line[ -]?up',title):
                return None
        if re.search(r'london|asia|mexico|tokyo|香港|伦敦',title) and topic == 'sundance':
            return None
        if re.search(r'short film|shorts program|短片', title):
            action = 'shorts'
        elif 'new frontier' in title:
            action = 'new-frontier'
        elif re.search(r'first titles|first wave|第一批', title):
            action = 'first-titles'
        else:
            action = 'lineup'
    elif topic == 'turner' and WIN.search(title):
        action = 'awards'
    elif topic in ('world-press-photo', 'sony-photo', 'globes', 'oscars') and FULL_RESULT.search(title):
        if re.search(r'regional|national|open competition|youth|student|shortlist|category|地区|区域', title):
            return None
        action = 'awards'
    else:
        return None
    years = set(re.findall(r'(?<!\d)20\d{2}(?!\d)', title))
    if len(years) > 1:
        return None
    result = {'story': f'{topic}:{action}', 'category': 'outcome' if action == 'awards' else 'announcement'}
    if years:
        result['edition_year'] = next(iter(years))
    return result
