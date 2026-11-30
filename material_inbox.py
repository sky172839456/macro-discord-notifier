"""Private IG topic inbox. Public facts only; never publishes to IG/member channels."""
from sender_identity import sender_name
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import gzip
import io
import os
import re
import html
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Asia/Taipei')
CHANNEL = '1567112861287710741'
GUILD = '1524947809499877486'
AI_SOURCES = (
    ('OpenAI News', 'https://openai.com/news/rss.xml', 'openai.com'),
    ('Google DeepMind', 'https://deepmind.google/blog/rss.xml', 'deepmind.google'),
    ('Google AI', 'https://blog.google/technology/ai/rss/', 'blog.google'),
    ('Hugging Face', 'https://huggingface.co/blog/feed.xml', 'huggingface.co'),
    ('Claude Platform Updates', 'https://platform.claude.com/docs/en/release-notes/feed.xml', 'platform.claude.com'),
    ('Claude Code Releases', 'https://github.com/anthropics/claude-code/releases.atom', 'github.com'),
)
STORY_SOURCES = (('The Verge', 'https://www.theverge.com/rss/index.xml', 'theverge.com'),)
RESEARCH_SOURCES = (
    ('Microsoft Research', 'https://www.microsoft.com/en-us/research/feed/', 'microsoft.com'),
    ('MIT AI', 'https://news.mit.edu/topic/mitartificial-intelligence2-rss.xml', 'news.mit.edu'),
    ('MIT Robotics', 'https://news.mit.edu/topic/mitrobotics-rss.xml', 'news.mit.edu'),
)
MATERIAL_SOURCES = AI_SOURCES + STORY_SOURCES + RESEARCH_SOURCES
NEW_SOURCE_NAMES = {row[0] for row in AI_SOURCES[2:] + STORY_SOURCES + RESEARCH_SOURCES}


def parse_source_feed(xml, name, host):
    """Share source identity/classification between production and no-send checks."""
    research = name in {r[0] for r in RESEARCH_SOURCES}
    rows = parse_ai_feed(xml, name, host,
                         ai=name in {r[0] for r in AI_SOURCES},
                         official=name not in {r[0] for r in STORY_SOURCES})
    for row in rows:
        row['material_research'] = research
    if name == 'Claude Code Releases':
        rows = [r for r in rows if r['url'].startswith('https://github.com/anthropics/claude-code/releases/tag/')]
        for row in rows:
            row['title'] = 'Claude Code '+row['title']
    return rows


def fetch_feed(url, attempts=1):
    from official_material_sources import allowed, fetch
    if allowed(url):
        return fetch(url, attempts=attempts)
    if url not in {r[1] for r in MATERIAL_SOURCES}:
        raise ValueError('unapproved material feed')
    request = Request(url, headers={'User-Agent': 'WV-material-inbox/1.0', 'Accept': 'application/rss+xml,application/xml', 'Accept-Encoding': 'identity'})
    with urlopen(request, timeout=15) as response:
        raw = response.read(2000001)
    if len(raw) > 2000000:
        raise ValueError('compressed feed too large')
    if raw.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = stream.read(4000001)
    if len(raw) > 4000000:
        raise ValueError('expanded feed too large')
    return raw.decode('utf-8-sig')
ANGLES = {
    'security': ('資安／服務事件', '涉及資安或服務異常，適合拆解事件、受影響範圍與已確認處置。',
                 '限動追蹤進展；資料核對完整後做Reels時間線或事件輪播。',
                 '核對當事方公告、事件日期、受害範圍、金額與追回進度；不要把傳聞或舊事故當新事件。'),
    'policy': ('政策／監管', '制度或適用範圍有變化，適合說明誰受影響、何時生效。',
               '貼文比較變更前後；Reels用一個實際情境解說。',
               '核對地區、生效日、適用對象及草案／通過／生效階段；不把提議當已實施。'),
    'ai': ('AI／新工具', 'AI模型、新工具、系統或研究進展，可轉成使用情境、方法與限制的解說，不限金融用途。',
           '限動介紹原始公告；Reels展示流程；輪播比較用途與限制。',
           '核對發布／開放時間、費用、實際可用範圍、研究條件；官方效能主張不等於獨立實測。'),
    'innovation': ('科技／新發明', '新系統、產品、載具或發明有具體進展，適合說明解決什麼問題、如何運作與目前做到哪一步，不限金融用途。',
                   '限動用有趣問題帶入；Reels解釋運作過程；輪播比較用途、現有做法與限制。',
                   '核對原始展示、日期與實際能力；明列構想／展示／原型／測試／開賣階段，區分廠商主張與獨立實測，不把示意影片當已量產。'),
    'business': ('企業／交易所進展', '合作、收購或服務變更可整理成具體改變與用戶影響。',
                 '限動快訊；貼文整理雙方、合作內容與實際落地階段。',
                 '核對雙方公告、金額與範圍、洽談／簽約／交割／上線階段；不把意向當完成。'),
    'interesting': ('趣聞／人物事件', '人物故事、反常事件、生活應用或文化趣事有具體敘事切入點，可做輕鬆但有知識點的內容，不限金融圈。',
                 '限動用一個問題帶出事件；Reels講故事；輪播補充背景與容易誤解的地方。',
                 '核對人物原話、原始日期與上下文；區分趣味、諷刺、傳聞與事實，不把轉帳等同買賣或替人物推測動機。'),
    'research': ('研究／市場知識', '有報告或研究可拆解方法、數據與限制，延伸成常青教材。',
                 '輪播拆成問題、研究發現、證據與限制；Reels解釋單一概念。',
                 '讀原始論文或報告，核對資料期間、樣本、方法與利益關係；不把相關性寫成因果。'),
}


def clean(value, limit):
    value = html.unescape(html.unescape(str(value)))
    value = re.sub(r'<[^>]*>', ' ', str(value))
    value = re.sub(r'[@`*\[\]<>]', '', value)
    return re.sub(r'\s+', ' ', value).strip()[:limit]


def public_url(url, host=None):
    parsed = urlparse(str(url))
    actual = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or parsed.username or parsed.password or not actual:
        return False
    if host and actual not in (host, 'www.'+host):
        return False
    return True


def parse_ai_feed(xml, name, host, *, ai=True, official=True):
    rows = []
    tree = ElementTree.fromstring(xml)
    atom = '{http://www.w3.org/2005/Atom}'
    entries = tree.findall('.//item') or tree.findall('.//'+atom+'entry')
    for entry in entries[:30]:
        title = entry.findtext('title') or entry.findtext(atom+'title') or ''
        summary = entry.findtext('description') or entry.findtext(atom+'summary') or entry.findtext(atom+'content') or ''
        url = entry.findtext('link') or ''
        if not url:
            link = next((x for x in entry.findall(atom+'link') if x.get('rel', 'alternate') == 'alternate'), None)
            url = link.get('href', '') if link is not None else ''
        date = entry.findtext('pubDate') or entry.findtext(atom+'published') or entry.findtext(atom+'updated') or ''
        try:
            published = parsedate_to_datetime(date) if ',' in date else datetime.fromisoformat(date.replace('Z', '+00:00'))
            if published.tzinfo is None or not public_url(url, host):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        row = {'id': sha256(url.encode()).hexdigest()[:24], 'title': clean(title, 300),
                     'summary': clean(summary, 6000 if name in ('Claude Platform Updates', 'Claude Code Releases') else 800), 'url': url, 'published': published,
                     'source': name, 'official': official, 'material_ai': ai}
        from material_source_copy import RELEASE_SOURCES, release_parts
        if name in RELEASE_SOURCES:
            row['summary_parts'] = release_parts(summary)
        rows.append(row)
    return rows


def collect_feed(xml, cfg, rows, audit=None):
    """Collect raw private candidates before member relevance/budget gates."""
    result = {'source': cfg['name']}
    try:
        host = (urlparse(cfg['url']).hostname or '').removeprefix('www.')
        parsed = parse_ai_feed(xml, cfg['name'], host, ai=False, official=cfg['official'])
        rows.extend(parsed)
        result.update(parsed=len(parsed), error=None)
    except Exception as exc:
        result.update(parsed=0, error=type(exc).__name__)
    if audit is not None:
        audit.append(result)


def topic(row):
    title = str(row.get('title', ''))
    body = title+' '+str(row.get('summary', ''))
    from official_material_sources import promotional_title
    if promotional_title(title) or re.search(r'\b(?:sponsored|presale|giveaway|airdrop|price prediction|stocks? to buy|hiring|webinar|podcast|live updates?)\b', title, re.I):
        return None
    from news_editorial import safety_candidate, retrospective, verified_security_explainer
    if verified_security_explainer(row):
        return "research"
    if safety_candidate(row) or mcp_incident(row):
        return 'security'
    if retrospective(row) or re.search(r'\b(?:weekly|monthly|daily) (?:recap|roundup|round-up|review)\b', title, re.I):
        return None
    if exchange_access_notice(title):
        return 'policy' if re.search(r'\b(?:regulator|regulatory|regulation|compliance|law)\b', body, re.I) else 'business'
    if (re.search(r'\b(?:U\.?S\.? Treasury|SEC|regulators?)\b', title, re.I)
            and re.search(r'\b(?:crypto exchange|exchange)\b', title, re.I)
            and re.search(r'\b(?:cut off|sanctions?|ban\w*|restrict\w*|charges?)\b', title, re.I)):
        return 'policy'
    from material_editorial import editorial_angle
    angle = editorial_angle(title, str(row.get('summary', '')))
    if angle in ('people', 'startup'):
        return 'business'
    if angle == 'politics':
        return 'policy'
    if angle in ('market', 'research_review', 'security_review'):
        return 'research'
    if angle == 'usage_review':
        return 'interesting'
    key = (row.get('category') or {}).get('key') if isinstance(row.get('category'), dict) else row.get('category')
    if key in ('regulation', 'finance_policy') or re.search(r'\b(?:law|regulation|regulator|legislation|monetary policy)\b', title, re.I):
        return 'policy'
    if re.search(r'\b(?:partnership|partners with|acquir\w*|acquisition|merger)\b', title, re.I):
        return 'business'
    from material_share_value import activity_kind
    if activity_kind(title):
        return 'business'
    if not row.get('material_ai') and listed_product(row):
        return 'business'  # Options/tokenized shares named after an AI company are not an AI release.
    if row.get('material_ai') or re.search(r'\b(?:artificial intelligence|openai|anthropic|deepmind|claude|chatgpt|gemini|AI|LLMs?|GPT|Copilot|machine learning|generative|agentic)\b', title, re.I):
        return 'ai'
    if re.search(r'\bMCP\b', title, re.I) and re.search(r'\b(?:stocks?|shares?) (?:price|rises?|falls?|gains?|drops?|surges?|rallies?)\b', title, re.I):
        return None  # A ticker reaction is not an MCP connection update.
    capability = integration_topic(title)
    if capability:
        return capability
    if row.get('source') == 'TradingView Blog' and re.search(r'\b(?:adds?|now|new|introduc\w*|support\w*|available|updates?)\b', title, re.I):
        return 'innovation'  # Product updates still require concrete source detail.
    if re.search(r'\b(?:study|research|paper|report finds|researchers)\b', title, re.I):
        return 'research'
    if innovation_candidate(title):
        return 'innovation'
    if re.search(r'\b(?:partnership|partners with|collaborat\w*|acquir\w*|acquisition|merger|launch\w*|expands?|investment)\b', title, re.I):
        return 'business'
    # Concrete story hooks from existing feeds, not a blanket catch-all for hype.
    if re.search(
        r'\b(?:bitcoin pizza|pizza day|solo miner|lottery miner|lost (?:bitcoin |crypto )?wallet|'
        r'dormant (?:bitcoin |crypto )?wallet|accidental(?:ly)?|mistaken(?:ly)?|'
        r'world record|guinness|meme culture|crypto wedding|bitcoin wedding|'
        r'(?:museum|game|gaming|video game|artist|community|animal|pet)\w* .{0,65}(?:unexpected|unusual|surprising|experiment|record|discovery)|'
        r'(?:robot|humanoid)\w* .{0,65}(?:dance|dances|cook|cooks|play|plays|learn|learns|paint|paints)|'
        r'(?:weird|surprising|unexpected) .{0,65}(?:experiment|invention|discovery|technology)|'
        r'(?:buys?|bought|pays?|paid) .{0,65} (?:with|using|in) (?:bitcoin|crypto|btc)|'
        r'(?:cz|changpeng zhao|vitalik buterin|elon musk) (?:says?|said|reveals?|responds?|jokes?|shares?))\b',
        title, re.I):
        return 'interesting'
    return 'research' if row.get('material_research') else None


def listed_product(row):
    """A tradable product on a company's shares/tokens, by title or official exchange source."""
    title = str(row.get('title', ''))
    if re.search(r'\b(?:stock options?|equity options?|tokeni[sz]ed (?:stocks?|shares?|equit(?:y|ies))|[bx]Stocks?|stock tokens?|pre-?IPO)\b', title, re.I):
        return True
    venue = r'\b(?:Binance|Bitget|Bybit|OKX|Coinbase|Kraken|Bitfinex)\b'
    instrument = r'\b(?:stocks?|shares|equit(?:y|ies)|options|futures|perpetuals?|trading pairs?|will list|lists|listing|IPO)\b'
    return bool(re.search(venue, title+' '+str(row.get('source', '')), re.I) and re.search(instrument, title, re.I))


def exchange_access_notice(title):
    """Service-access changes are private research leads, never signup advice."""
    exchange = r'\b(?:Binance|Bitget|Bitfinex|Bybit|OKX|Coinbase|Kraken|crypto exchanges?)\b'
    access = r'\b(?:registrations?|sign.?ups?|onboarding|verification|KYC|services?|accounts?|withdrawals?)\b'
    change = r'\b(?:restrict\w*|unavailable|suspend\w*|halt\w*|stop\w*|resume\w*|eligibility|no longer|not available|clos(?:e|es|ing)|pull crypto)\b'
    return bool(re.search(exchange, title, re.I) and re.search(access, title, re.I) and re.search(change, title, re.I))





def mcp_incident(row):
    """Private tech-source candidates only; public asset-safety routing is unchanged."""
    from news_editorial import INCIDENT, ACTION, EXPLAINER, retrospective, commentary_only, current_safety_evidence
    title = str(row.get('title', ''))
    context = re.search(r'\b(?:MCP|Model Context Protocol)\b', title, re.I)
    if not context or retrospective(row) or commentary_only(row):
        return False
    if re.search(EXPLAINER, title, re.I) and not current_safety_evidence(row):
        return False
    body = title + ' ' + str(row.get('summary', ''))
    return bool(re.search(INCIDENT, title, re.I) and re.search(ACTION, body, re.I))


def integration_topic(title):
    """A concrete new connection/workflow, not a keyword-only MCP mention."""
    if re.search(r'\b(?:stocks?|shares?|price prediction)\b', title, re.I):
        return None
    action = r'\b(?:support\w*|connect\w*|integrat\w*|adds?|enable\w*|introduc\w*|launch\w*|releas\w*|rolls? out|now available|now works|compatible)\b'
    if not re.search(action, title, re.I):
        return None
    protocol = re.search(r'\bModel Context Protocol\b', title, re.I)
    mcp = re.search(r'\bMCP\b', title, re.I)
    context = re.search(r'\b(?:servers?|clients?|support\w*|connect\w*|integrat\w*|compatible)\b', title, re.I)
    if protocol or (mcp and context):
        return 'ai'
    product = re.search(r'\b(?:tools?|apps?|platforms?|editors?|browsers?|services?|software|SDKs?|APIs?)\b', title, re.I)
    capability = re.search(r'\b(?:connectors?|plugins?|plug-ins?|extensions?|automation|automated workflows?|integrat\w*|connect\w*|interoperability)\b', title, re.I)
    return 'innovation' if product and capability else None


def innovation_candidate(title):
    """Concrete developments from the approved tech feed, without a finance gate."""
    subject = r'\b(?:robots?|humanoids?|flying cars?|eVTOLs?|air taxis?|drones?|wearables?|batter(?:y|ies)|chips?|quantum computers?|telescopes?|satellites?|fusion reactors?|solar cells?|smart glasses|3D print\w*|inventions?|prototypes?|open-source (?:apps?|tools?|systems?)|new (?:apps?|tools?|systems?|devices?))\b'
    development = r'\b(?:unveil\w*|introduc\w*|reveal\w*|announc\w*|debut\w*|launch\w*|releas\w*|demonstrat\w*|invent\w*|develop\w*|test\w*|prototype\w*|builds?|built|can|first flight)\b'
    # A named tech company alone or a share-price move is not a new invention.
    if re.search(r'\b(?:stock|shares?) (?:price|rises?|falls?|gains?|drops?|surges?|rallies?)\b', title, re.I):
        return False
    return bool(re.search(subject, title, re.I) and re.search(development, title, re.I))


def urgent(row):
    if row['material_topic'] == 'security':
        return True
    return row['material_topic'] == 'policy' and bool(re.search(
        r'\b(?:enacts?|enacted|approves?|approved|court orders|signs? into law|emergency|imposes? sanctions?|capital controls?)\b',
        str(row.get('title', '')), re.I))


def key(row):
    value = str(row.get('url', ''))+'|'+str(row.get('title', ''))+'|'+str(row.get('summary', ''))
    return sha256(value.encode()).hexdigest()[:32]


def equivalent(a, b):
    from crypto_news_notifier import same_news_event
    # 新聞頻道的「同一提款恢復只發一張」不套在私素材：素材由下面 same_milestone 判斷
    # 晚到的報導有沒有新事實（例：CoinDesk 多寫「少數網路仍維護暫停」），有就仍是候選。
    return key(a) == key(b) or same_news_event(a, b, milestones=False)


# Same milestone retold by several outlets. 2026-11-27: Cointelegraph, CoinDesk and
# Decrypt each produced a private card for one official Binance notice
# (95c463396a034f1ab3994814225e6d69, withdrawal suspension fully lifted). Conservative:
# the same official article ID, or the same named actor with the same headline action
# family within 48h; a report adding any amount, number, asset or scope limit that the
# inbox has not already collected is still a new candidate.
OFFICIAL_ID = re.compile(r'binance\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?support/announcement/(?:detail/)?([a-f0-9]{28,40})\b'
                         r'|bitget\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?support/articles/(\d+)\b', re.I)
_SERVICE = r'(?:withdrawals?|deposits?|trading|transfers?|services?)'
_PAUSE = r'(?:suspensions?|halts?|pauses?|freezes?|restrictions?)'
ACTION_FAMILIES = (
    ('service_restored', re.compile(
        r'\b(?:resum\w*|restor\w*|reopen\w*|re-?enabl\w*|lift\w*)\s+(?:\S+\s+){0,3}?' + _SERVICE + r'(?:\s+' + _PAUSE + r')?\b'
        r'|\b' + _SERVICE + r'\s+(?:\S+\s+){0,3}?(?:resum\w*|restor\w*|reopen\w*|back online)\b'
        r'|\b(?:withdrawal|deposit|trading|service)s?\s+' + _PAUSE + r'\s+(?:(?:is|are|has been|have been)\s+)?(?:now\s+)?(?:over|lifted|ended)\b'
        r'|\b(?:withdrawal|deposit|service)s?\s+recovery\b', re.I)),
    ('service_halted', re.compile(
        r'\b(?:halt\w*|suspend\w*|paus\w*|freez\w*|froze|stop\w*|disabl\w*)\s+(?:\S+\s+){0,2}?' + _SERVICE + r'\b'
        r'|\b' + _SERVICE + r'\s+(?:(?:are|were|is|was|remain|remains|again)\s+)?(?:halted|suspended|paused|frozen|stopped|disabled|unavailable)\b', re.I)),
    ('funds_recovered', re.compile(
        r'\b(?:recover(?:s|ed|ing)?|freez(?:es|ing)|froze|frozen|seiz(?:es|ed|ing|ures?)|return(?:s|ed|ing)?|clawed back|forfeit\w*)\s+'
        r'(?:(?:the|of|more than|over|about|nearly|some)\s+)*(?:stolen\s+)?(?:funds?|assets?|crypto|tokens?|USDC|USDT|\$\s?\d)', re.I)),
    ('compensation', re.compile(r'\b(?:reimburs\w*|compensat\w*|refund\w*|make (?:users|customers) whole)\b', re.I)),
)
_MONEY = r'\$\s?\d+(?:\.\d+)?\s*(?:k|thousand|mn|m|million|bn|b|billion)\b'
# "$6.3B hack" / "$6.4B Hack": outlets round the incident size differently; that
# context is not a new fact (numbers are never rewritten, only compared).
_INCIDENT_AMOUNT = re.compile(_MONEY + r'(?:\s+(?:crypto|exchange|security|record))?\s+(?:hack|exploit|theft|heist|breach|attack|drain)\w*', re.I)
_ASSET_NAMES = {'bitcoin': 'btc', 'ether': 'eth', 'ethereum': 'eth', 'solana': 'sol', 'tron': 'trx', 'ripple': 'xrp',
                'tether': 'usdt', 'dogecoin': 'doge', 'cardano': 'ada', 'toncoin': 'ton', 'polygon': 'pol',
                'avalanche': 'avax', 'arbitrum': 'arb', 'litecoin': 'ltc', 'hedera': 'hbar'}
_ASSET_TICKERS = {'BTC', 'ETH', 'SOL', 'TRX', 'XRP', 'BNB', 'USDT', 'USDC', 'DOGE', 'ADA', 'TON', 'POL', 'MATIC',
                  'AVAX', 'ARB', 'SUI', 'APT', 'LTC', 'HBAR'}
MILESTONE_HOURS, BACKGROUND_DAYS = 48, 7


def action_families(title):
    title, found = str(title or ''), set()
    for name, pattern in ACTION_FAMILIES:
        if pattern.search(title):
            found.add(name)
            if name == 'service_restored':
                # "Lifts Withdrawal Suspension" restores service; it is not a new halt.
                title = pattern.sub(' ', title)
    return frozenset(found)


def official_ids(row):
    refs = [row.get('url', ''), row.get('summary', ''), *[r.get('url', '') for r in row.get('related_sources') or []]]
    return {a or b for value in refs for a, b in OFFICIAL_ID.findall(str(value or ''))}


def _actor(row, body=False):
    from news_editorial import entity
    title = str(row.get('title', ''))
    return (entity(title) or (entity(str(row.get('summary', ''))) if body else None)
            or (entity(str(row.get('source', ''))) if row.get('official') else None))


def _facts(row):
    from crypto_news_notifier import money_amounts
    text = re.sub(r'https?://\S+', ' ', str(row.get('title', ''))+' '+str(row.get('summary', '')))
    incident = set()
    for match in _INCIDENT_AMOUNT.finditer(text):
        incident |= money_amounts(match.group(0))
    rest = _INCIDENT_AMOUNT.sub(' ', text)
    money = money_amounts(rest)
    rest = re.sub(_MONEY, ' ', rest, flags=re.I)
    rest = re.sub(r'\b\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?\b', ' ', rest)  # announcement stamp
    numbers = {n.replace(',', '') for n in re.findall(r'(?<![\w.])\d[\d,]*(?:\.\d+)?%?', rest)}
    assets = {v for k, v in _ASSET_NAMES.items() if re.search(r'\b'+k+r'\b', text, re.I)}
    assets |= {t.lower() for t in re.findall(r'\b[A-Z]{2,5}\b', text) if t in _ASSET_TICKERS}
    return incident, money, numbers, assets


def adds_new_fact(row, milestone, background):
    from material_source_copy import SCOPE_QUALIFIER
    incident, money, numbers, assets = _facts(row)
    known = [_facts(r) for r in [*milestone, *background]]
    k_incident, k_money, k_numbers, k_assets = (set().union(*[k[i] for k in known]) for i in range(4))
    if any(not any(abs(a-b) <= 0.03*max(a, b) for b in k_incident | k_money) for a in incident):
        return True
    if money - k_money - k_incident or numbers - k_numbers or assets - k_assets:
        return True
    # A limit ("a small number of networks remain paused") that no card of this
    # milestone carried is information, not repetition.
    text = lambda r: str(r.get('title', ''))+' '+str(r.get('summary', ''))
    return bool(SCOPE_QUALIFIER.search(text(row)) and not any(SCOPE_QUALIFIER.search(text(r)) for r in milestone))


def same_milestone(raw, items):
    """Return the inbox item this candidate only repeats, or None (conservative)."""
    from notification_quality import published_time
    try:
        at = published_time(raw['published'])
    except (KeyError, TypeError, ValueError):
        return None
    ids, families, actor = official_ids(raw), action_families(raw.get('title')), _actor(raw)
    if not ids and not (families and actor):
        return None
    milestone, background = [], []
    for item in items:
        try:
            gap = abs(published_time(item['published']) - at)
        except (KeyError, TypeError, ValueError):
            continue
        if item.get('url') == raw.get('url') or gap > timedelta(days=BACKGROUND_DAYS):
            continue
        # A candidate parked for low value must not suppress a better report of it.
        live = item.get('status') in ('notified', 'delivery_unknown', 'queued') or (
            item.get('status') == 'quality_hold' and item.get('quality_hold_reason') in ('render_quality', 'copy_retry_backoff'))
        if live and ((ids and ids & official_ids(item)) or (
                gap <= timedelta(hours=MILESTONE_HOURS) and families and actor
                and actor == _actor(item) and action_families(item.get('title')) == families)):
            milestone.append(item)
        elif actor and _actor(item, body=True) == actor:
            background.append(item)
    if not milestone or adds_new_fact(raw, milestone, background):
        return None
    return milestone[0]


def source_links(row):
    """Deduplicate article URLs, then label distinct reports from one publisher once."""
    from crypto_news_notifier import canonical_url
    refs = [{'source': row.get('source', '來源'), 'url': row['url']}, *row.get('related_sources', [])]
    groups, seen = {}, set()
    for ref in refs:
        url = ref.get('url', '')
        if not public_url(url):
            continue
        identity = canonical_url(url)
        if identity in seen:
            continue
        seen.add(identity)
        name = clean(ref.get('source') or '來源', 60)
        group = groups.setdefault(name.casefold(), {'name': name, 'urls': []})
        group['urls'].append(url)
        if len(seen) == 3:
            break
    lines = []
    for group in groups.values():
        urls, name = group['urls'], group['name']
        if len(urls) == 1:
            lines.append(f'[{name}]({urls[0]})')
        else:
            reports = [f'[主文]({urls[0]})']
            reports.extend(f'[相關報導 {i}]({url})' for i, url in enumerate(urls[1:], 1))
            lines.append(name+'：'+' · '.join(reports))
    return '\n'.join(lines)


def card(row, now):
    # Reclassify only this unsent rendering, without reopening delivered history.
    row = dict(row)
    selected = topic(row)
    from material_editorial import editorial_angle
    if selected and row.get('material_topic') == 'ai' and editorial_angle(str(row.get('title', '')), str(row.get('summary', ''))):
        row['material_topic'] = selected
    label = ANGLES[row['material_topic']][0]
    from material_editorial import editorial_angle
    angle = editorial_angle(str(row.get('title', '')), str(row.get('summary', '')))
    if angle == 'startup':
        label = '企業／創業應用'
    elif angle == 'politics':
        label = '政治／公共治理'
    from material_share_value import activity_kind
    if activity_kind(str(row.get('title', ''))):
        label = '活動／產品條件'
    from notification_quality import checked_translation, chinese_points, published_time
    title = clean(row.get('title_zh', ''), 800)
    try:
        title = checked_translation(row['title'], title)
    except ValueError:
        title = f'{label}候選｜原文標題待中文核對'
    points = chinese_points(row)
    from material_source_copy import excerpt_parts, display_points
    facts = display_points(points or excerpt_parts(row))
    from material_editorial import review
    editorial = review(row, now, focus=title if '原文標題待中文核對' not in title else row['title'])
    status = ('官方自行公布，不等於獨立實測；適用範圍與發布階段以原文為準。' if row['material_topic'] == 'ai' and row.get('official') else
              '官方來源候選；列示內容仍須核對範圍與實施階段。' if row.get('official') else
              '媒體報導候選；尚未以直接官方資料完成獨立核實。')
    from material_source_copy import scope_caveat
    status += scope_caveat(row)
    fields = [
        {'name': '📌 來源內容'+('（中文未完整核對，保留原文片段）' if not points else ''), 'value': facts or '請開啟原文核對。', 'inline': False},
        {'name': '🔎 查證狀態', 'value': status, 'inline': False},
    ]
    links = source_links(row)
    fields.append({'name': '🔗 來源與時間', 'value': links+f'\n原文：{published_time(row["published"]).astimezone(TZ):%Y/%m/%d %H:%M}\n收錄：{now.astimezone(TZ):%Y/%m/%d %H:%M}（台灣）', 'inline': False})
    result = {'title': '📝 素材候選｜'+title, 'description': f'分類：{label}\n\n**製作優先度　{editorial["display"]} {editorial["stars"]}/5**\n星等為製作優先度，非查證評等。',
              'fields': fields, 'color': 0xB99B66, 'timestamp': now.isoformat(),
              'footer': {'text': 'WV素材整理｜先查證再製作｜不會自動發布IG'}}
    if len(title)>180:
        result['title']='📝 素材候選｜'+label
        result['description']+='\n完整中文標題：'+title
    if any(len(f['value']) > 1024 for f in fields) or sum(len(f['name'])+len(f['value']) for f in fields)+len(result['description']) > 5500:
        raise ValueError('material card exceeds bounds')
    return result


def verify_destination(webhook):
    # GET only; never guess a public/log destination when the new secret is absent.
    parsed = urlparse(webhook)
    if parsed.scheme != 'https' or parsed.hostname not in ('discord.com', 'discordapp.com') or not parsed.path.startswith('/api/webhooks/'):
        raise ValueError('invalid material webhook')
    with urlopen(Request(webhook, headers={'User-Agent': 'WV-material-inbox/1.0'}), timeout=15) as response:
        meta = json.load(response)
    if str(meta.get('channel_id')) != CHANNEL or str(meta.get('guild_id')) != GUILD:
        raise ValueError('material destination mismatch')


class DeliveryUncertain(RuntimeError):
    """A request might have reached Discord. Do not auto-replay it."""


def send_card(webhook, embed, username):
    from notification_format import readable_card
    embed = readable_card({**embed, 'author': {'name': 'W VIEWTURE｜私人素材整理'}})
    from content_contract import require_payload
    require_payload([embed])
    payload = json.dumps({'username': sender_name('material_inbox'), 'embeds': [embed], 'allowed_mentions': {'parse': []}}).encode()
    request = Request(webhook+'?wait=true', data=payload, headers={'Content-Type': 'application/json', 'User-Agent': 'WV-material-inbox/1.0'}, method='POST')
    try:
        with urlopen(request, timeout=25) as response:
            result = json.load(response)
    except HTTPError:
        raise  # Explicit HTTP rejection remains queued for the existing next scan.
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise DeliveryUncertain('material delivery not confirmed') from exc
    if str(result.get('channel_id')) != CHANNEL or not str(result.get('id', '')).isdigit():
        raise DeliveryUncertain('material response not confirmed')
    return str(result['id'])


# 2026-11-30 本人選「改成不算」：只送發布 24 小時內的待送素材，超過的永遠不會送，
# 改標 expired（過期未送），不再算進待送、退避重試與巡檢警告；紀錄留到 30 天清除，
# 去重照舊。來源把同一篇改成新的發布時間時，回到一般流程重新評估。
SEND_WINDOW = timedelta(hours=24)
UNSENT = ('queued', 'quality_hold', 'expired')


def run(rows, state, now, *, fetch, send, persist, enrich=None, verify=verify_destination):
    if os.getenv('MATERIAL_INBOX_ENABLED') != '1':
        return 0
    webhook = os.getenv('DISCORD_MATERIAL_WEBHOOK_URL')
    if not webhook:
        print('素材整理：私人目的地未設定，不改送其他頻道。')
        return 0
    box = state.get('material_inbox_v1')
    if box is None:
        state['material_inbox_v1'] = {'started_at': now.isoformat(), 'items': [], 'source_status': [], 'source_started_at': {n: now.isoformat() for n in NEW_SOURCE_NAMES}}
        persist()
        return 0  # New feature starts now; do not replay old feed entries.
    from notification_quality import published_time
    if not isinstance(box, dict) or not isinstance(box.get('items'), list) or not box.get('started_at'):
        raise ValueError('material ledger invalid; do not initialize or resend')
    started = published_time(box['started_at'])
    if started.tzinfo is None:
        raise ValueError('material start timestamp invalid')
    combined = list(rows)
    statuses = []
    for name, url, host in MATERIAL_SOURCES:
        try:
            parsed = parse_source_feed(fetch(url, attempts=1), name, host)
            if not parsed:
                raise ValueError('empty official AI feed')
            if name in NEW_SOURCE_NAMES:
                source_starts = box.setdefault('source_started_at', {})
                if not isinstance(source_starts, dict):
                    raise ValueError('material source ledger invalid')
                source_start = source_starts.setdefault(name, now.isoformat())
                parsed = [r for r in parsed if r['published'] >= published_time(source_start)]
            combined.extend(parsed)
            statuses.append({'source': name, 'readable': True, 'parsed': len(parsed)})
        except Exception as exc:
            statuses.append({'source': name, 'readable': False, 'reason': type(exc).__name__})
    box['source_status'] = statuses
    from official_material_sources import collect
    official_rows, official_statuses = collect(now, box.setdefault('official_sources_v1', {}), fetch=fetch)
    combined.extend(official_rows)
    statuses.extend(official_statuses)
    box['items'] = [r for r in box['items'] if published_time(r['published']) >= now-timedelta(days=30)]
    decisions = []
    from material_quality import selection, hint, card_issues, VERSION
    for raw in combined:
        evidence = {'key': key(raw), 'source': raw.get('source', ''), 'recall_hint': hint(raw)}
        decisions.append(evidence)
        try:
            date = published_time(raw['published'])
            if date.tzinfo is None:
                evidence['decision'] = 'invalid_source'
                continue
        except (KeyError, ValueError, TypeError):
            evidence['decision'] = 'invalid_source'
            continue
        selected = topic(raw)
        if date < max(started, now-timedelta(hours=24)) or date > now+timedelta(minutes=5):
            evidence['decision'] = 'outside_window'
            continue
        if not public_url(raw.get('url')):
            evidence['decision'] = 'invalid_source'
            continue
        if not selected:
            evidence['decision'] = 'no_topic'
            continue
        evidence['decision'] = 'accepted'

        old = next((r for r in box['items'] if equivalent(raw, r)), None)
        if not old:
            old = same_milestone(raw, box['items'])
            if old:
                evidence['match'] = 'same_milestone'
        if old:
            evidence['key'] = old.get('material_key', key(old))
            if old.get('status') in UNSENT and old.get('url') == raw.get('url') and old.get('title') == raw.get('title'):
                from content_contract import source_hash
                before_hash=source_hash(old)
                if raw.get('summary'):
                    if raw['summary']!=old.get('summary') and 'summary_parts' not in raw:
                        old.pop('summary_parts',None)
                    old['summary'] = raw['summary']
                if 'summary_parts' in raw:
                    old['summary_parts'] = raw['summary_parts']
                old['published']=date.isoformat()
                if source_hash(old)!=before_hash:
                    old.pop('copy_retry',None)
            refs = old.setdefault('related_sources', [])
            if raw['url'] != old['url'] and all(r['url'] != raw['url'] for r in refs) and len(refs) < 2:
                refs.append({'source': raw.get('source', '來源'), 'url': raw['url']})
            continue
        row = {k: raw.get(k) for k in ('id', 'title', 'summary', 'summary_parts', 'url', 'source', 'official', 'title_zh', 'summary_zh_points', 'event_context') if raw.get(k) is not None}
        row.update(published=date.isoformat(), material_key=key(raw), material_topic=selected, status='queued', collected_at=now.isoformat())
        box['items'].append(row)
    # Re-evaluate only unsent candidates; never reopen delivered/unknown items.
    for item in box['items']:
        if item.get('status') in UNSENT:
            if published_time(item['published']) < now-SEND_WINDOW:
                if item.get('status') != 'expired':
                    # Keep why it was waiting as evidence; the new status only says it can no longer send.
                    item.update(expired_from={'status': item.get('status'), 'reason': item.get('quality_hold_reason')},
                                status='expired', quality_hold_reason='outside_send_window', expired_at=now.isoformat())
                continue
            item.pop('expired_at', None); item.pop('expired_from', None)
            selected = topic(item)
            if selected:
                item['material_topic'] = selected
            reason = selection(item, now) if selected else 'no_longer_relevant'
            retry=item.get('copy_retry') or {}
            if not reason and retry.get('next_at') and published_time(retry['next_at'])>now:
                reason='copy_retry_backoff'
            item['status'] = 'quality_hold' if reason else 'queued'
            item['quality_hold_reason'] = reason
    by_key = {r.get('material_key'):r for r in box['items']}
    for evidence in decisions:
        item = by_key.get(evidence['key'])
        if evidence['decision']=='accepted' and item and item.get('status')=='quality_hold':
            evidence.update(decision='quality_hold', reason=item.get('quality_hold_reason'))
    box['selection_audit'] = {'version': VERSION, 'started_at': now.isoformat(), 'decisions': decisions}
    box['items'] = box['items'][-500:]
    persist()  # Outbox is durable before a send can fail.
    waiting = [r for r in box['items'] if r.get('status') == 'queued' and published_time(r['published']) >= now-SEND_WINDOW]
    waiting.sort(key=lambda r: (urgent(r), r['published']), reverse=True)
    print(json.dumps({'material_diagnostics': {
        'eligible_queued': len(waiting),
        'quality_held': sum(r.get('status') == 'quality_hold' for r in box['items']),
        'expired_unsent': sum(r.get('status') == 'expired' for r in box['items']),
        'raw_candidates': len(decisions),
        'delivery_unknown': sum(r.get('status') == 'delivery_unknown' for r in box['items']),
        'notified_retained': sum(r.get('status') == 'notified' for r in box['items']),
        'sources': statuses}}, ensure_ascii=True))
    if not waiting:
        box['selection_audit']['completed_at'] = now.isoformat()
        persist()
        return 0
    verify(webhook)
    count = 0
    for row in waiting:
        if count >= 2:
            break  # Batch only; no daily quota. Remaining candidates wait for the next scan.
        if enrich:
            # Reuse the existing checked free provider; no generated facts or new paid API.
            try:
                from notification_quality import checked_translation
                from material_source_copy import release_title
                row['title_zh'] = checked_translation(row['title'], release_title(row) or enrich(row['title']))
                from material_source_copy import excerpt_parts, VERSION as COPY_VERSION
                from news_auto_recovery import checked_copy
                from content_contract import stamp, article_issues
                if row.get('material_copy_version') != COPY_VERSION or article_issues(row,required=True):
                    row['summary_zh_points'] = []
                    pairs = []
                    parts = excerpt_parts(row)
                    row['summary_check_source'] = '\n'.join(parts)
                    for part in parts:
                        try:
                            translated = checked_copy(part, enrich(part))
                            row['summary_zh_points'].append(translated)
                            pairs.append({'source':part,'zh':translated})
                        except Exception:
                            continue
                    stamp(row,pairs)
                    # Partial failure retries naturally; never cache success for
                    # a paragraph whose qualifier/translation was dropped.
                    row['material_copy_version'] = COPY_VERSION if len(pairs)==len(parts) and parts else 0
                    row['content_contract']['complete_selected_excerpt'] = len(pairs)==len(parts) and bool(parts)
            except Exception:
                pass
        try:
            rendered = card(row, now)
            row['render_audit'] = {'checked_at': now.isoformat(), 'issues': card_issues(row, rendered), 'curation_version': VERSION}
            from content_contract import strict, final_article_issues
            if strict():
                row['render_audit']['issues'] += final_article_issues([row],rendered,now)
                proof=row.get('content_contract') or {}
                if not proof.get('complete_selected_excerpt'):
                    row['render_audit']['issues'].append('incomplete_selected_excerpt')
                row['render_audit']['issues']=list(dict.fromkeys(row['render_audit']['issues']))
            blockers = set(row['render_audit']['issues']) - {'translation_pending'}
            if blockers:
                row['status'], row['quality_hold_reason'] = 'quality_hold', 'render_quality'
                failed=int((row.get('copy_retry') or {}).get('attempts',0))+1
                row['copy_retry']={'attempts':failed,'next_at':(now+timedelta(minutes=min(120,15*2**min(failed-1,3)))).isoformat()}
                persist()
                continue
            message_id = send(webhook, rendered, 'WV素材整理｜私人選題')
        except DeliveryUncertain:
            row['status'], row['delivery_checked_at'] = 'delivery_unknown', now.isoformat()
            persist()
            print('素材整理：本則送達未確認，保留紀錄、停止自動重送，待讀回核對。')
            continue
        except ValueError:
            row['status'],row['quality_hold_reason']='quality_hold','render_quality'
            row['render_audit']={'checked_at':now.isoformat(),'issues':['render_or_payload_invalid']}
            failed=int((row.get('copy_retry') or {}).get('attempts',0))+1
            row['copy_retry']={'attempts':failed,'next_at':(now+timedelta(minutes=min(120,15*2**min(failed-1,3)))).isoformat()}
            persist()
            continue
        if message_id:
            row['message_id'] = str(message_id)
        row['status'], row['notified_at'] = 'notified', now.isoformat()
        row.pop('copy_retry',None)
        persist()  # A later failed send must not replay an already confirmed item.
        count += 1
    box['selection_audit']['completed_at'] = now.isoformat()
    box['selection_audit']['sent'] = count
    persist()
    return count
