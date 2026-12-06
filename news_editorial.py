"""Conservative editorial gates. No LLM facts, price forecasts or external state."""
from __future__ import annotations

import re
import hashlib
from datetime import timedelta

from notification_quality import published_time, TAIPEI

ALIASES = {
    'circle': ('circle',),
    'payward': ('payward', 'kraken'), 'ledger': ('ledger',), 'trezor': ('trezor',),
    'strategy': ('strategy', 'microstrategy'), 'bitmine': ('bitmine',),
    'coinbase': ('coinbase',), 'binance': ('binance',), 'bybit': ('bybit',),
    'bitget': ('bitget',), 'okx': ('okx',), 'metamask': ('metamask',),
    'solana': ('solana',), 'ethereum': ('ethereum',), 'blackrock': ('blackrock',),
    'standard_chartered': ('standard chartered',),
}
ASSET_CONTEXT = r'\b(?:crypto|bitcoin|btc|ether(?:eum)?|defi|token|wallet|stablecoin|usdt|usdc|tether|circle|exchange|ledger|trezor|metamask|coinbase|binance|bybit|bitget|kraken|okx)\b'
INCIDENT = r'\b(?:unauthori[sz]ed (?:token )?(?:mint(?:ing)?|issuance)|hack(?:s|ed|ing)?|exploit(?:s|ed|ation)?|breach(?:es)?|drain(?:s|ed)?|phishing|stolen|stole|thefts?|wrench attacks?|knife assault|tamper(?:ed|ing)?|implants?|compromis(?:ed|e)|vulnerabilit(?:y|ies)|malicious firmware|supply.chain attacks?|withdrawals? (?:halted|suspended|paused)|major outage|depeg(?:s|ged)?)\b'
HISTORY = r'\b(?:jailed|sentenced|anniversary|last year|years? ago|historical|retrospective)\b'
EXPLAINER = r'^(?:why|how|what|can|opinion[:：]|explained[:：])\b|\b(?:explainer|price prediction|could reach|will hit|safest wallets?)\b'
ACTION = r'\b(?:pull|recall|halt(?:ed|s)?|suspend(?:ed|s)?|paus(?:e|ed|es)|warn(?:s|ed)?|confirm(?:s|ed)?|report(?:s|ed)?|discover(?:s|ed)?|detect(?:s|ed)?|investigat\w*|claimed|lost|steal|stole|stolen|drain(?:s|ed)?|hack(?:s|ed|ing)?|exploit(?:s|ed)?|breach(?:es)?|implants?|tamper(?:ed|ing)?|major outage|depeg(?:s|ged)?)\b'


def text(item):
    return f"{item.get('title', '')} {item.get('summary', '')}"


# 2026-11-26 本人要修「CNBC 署名分析被標成媒體報導」：CNBC RSS 標題以「姓氏:」開頭的是記者署名分析
# （原站 Peterson 頁標 Analysis、Liesman 頁標作者），不是受訪者發言，也不是一般事實報導。
# RSS 沒有其他欄位可分辨；只認已核對作者＋cnbc.com，其他「名字:」標題維持原判斷。值是曾出現的中文音譯。
SIGNED_ANALYSIS = {'Peterson': ('彼得森', '彼特森', '彼德森', '皮特森'), 'Liesman': ('利斯曼', '李斯曼', '里斯曼')}


def signed_analysis(item):
    """Checked CNBC columnist byline, else None; the name is the author, never a quoted speaker."""
    from urllib.parse import urlsplit
    host = (urlsplit(str(item.get('url') or '')).hostname or '').lower()
    if host != 'cnbc.com' and not host.endswith('.cnbc.com'):
        return None
    match = re.match(r'\s*(' + '|'.join(SIGNED_ANALYSIS) + r')\s*:\s+\S', str(item.get('title') or ''))
    return match[1] if match else None


VERIFIED_ETF_FLOW_FINGERPRINT = 'e8c34378d581e333058d06fd315e87dbe5f57ebf3b90c9b2b0da5b8dab0829d6'


def verified_etf_flow_reaction(item):
    """Only the verified full headline+summary pair; any changed detail falls back."""
    value = re.sub(r'\s+', ' ', text(item).replace('’', "'").replace('‘', "'").strip()).casefold()
    return hashlib.sha256(value.encode('utf-8')).hexdigest() == VERIFIED_ETF_FLOW_FINGERPRINT


def acquisition_with_only_old_incident(value):
    """An acquisition's explicitly older hack is background, not a new alert."""
    if not re.search(r'\b(?:acquisition|acquires?|acquiring|merger)\b', value, re.I):
        return False
    historical = (r'\b(?:(?:\d+|a|several|two|three|a few)\s+)?'
                  r'(?:weeks?|months?|years?)\s+(?:after|following)\s+'
                  r'(?:(?:a|the)\s+)?(?:\$?\d[\d,.]*(?:\s?(?:million|billion|[mbk]))?\s+)?'
                  r'(?:crypto\s+)?(?:hack|exploit|breach|attack|theft)\b')
    return only_old_incident(value, historical)


def only_old_incident(value, historical):
    """The text names an older incident (``historical``) and nothing newer about it."""
    remaining, count = re.subn(historical, ' ', value, flags=re.I)
    if not count:
        return False
    # 舊事故可作收購背景；同篇損失、受害者或資金處置仍走原資安檢查。
    progress = (r'\b(?:loss(?:es)?|lost|damage\w*|victims?|affected|impacted|'
                r'recover\w*|compensat\w*|reimburs\w*|refund\w*|restitut\w*|'
                r'recoup\w*|repatriat\w*|freez\w*|froze\w*|seiz\w*|unfreez\w*|'
                r'(?:funds?|assets?)\s+(?:(?:have|has|been|were|are|being|now)\s+){0,4}return\w*|'
                r'return\w*\s+(?:the\s+)?funds?|'
                r'(?:additional|more)\s+(?:customers?|users?|wallets?|accounts?)|'
                r'ongoing\s+attack|active\s+attack|new\s+incident|'
                r'revised\s+estimat\w*|updated\s+estimat\w*)\b')
    return not (re.search(INCIDENT, remaining, re.I)
                or re.search(progress, remaining, re.I)
                or re.search(r'\b(?:recall\w*|halt\w*|suspend\w*|paus\w*|resum\w*|restor\w*)\b', remaining, re.I))


def current_safety_evidence(item):
    """A report containing an explicit new incident still enters the safety inbox."""
    return any(re.search(r'\b(?:new|today|ongoing|active|currently)\b', sentence, re.I)
               and re.search(INCIDENT, sentence, re.I)
               and re.search(ACTION, sentence, re.I)
               for sentence in re.split(r'[.;!?]', text(item)))


# 培訓、研討會、合作或活動公告只是「談」資安；主體不是新事故，不走重大快訊。
TRAINING_EVENT = (r'\b(?:trains?|trained|training|teach(?:es|ing)?|taught|educat(?:es|ed|ing)|'
                  r'workshops?|seminars?|webinars?|bootcamps?|masterclass(?:es)?|summits?|'
                  r'partners?\s+with|partnership|teams?\s+up\s+with|joins?\s+forces\s+with|'
                  r'memorandum of understanding|mou)\b')
FRESH_ACTION = (r'\b(?:(?:froze|frozen|freez\w*|seiz\w*|recover\w*|confiscat\w*|return\w*|clawed back)\s+'
                r'(?:about\s+|over\s+|more than\s+|nearly\s+|roughly\s+|around\s+|some\s+)?'
                r'(?:\$\s?\d|\d[\d,.]*\s*(?:million|billion|btc|eth|usdt|usdc)\b)|'
                r'(?:was|were|has been|have been|got|is being|are being)\s+(?:hacked|drained|exploited|breached|compromised|stolen)\b|'
                r'(?:hackers?|attackers?|exploiters?|thieves|scammers?)\s+(?:drained|stole|siphoned|exploited)\b|'
                r'(?:withdrawals?|deposits?)\s+(?:(?:are|were|was|have been|has been)\s+)?(?:halted|suspended|paused)\b|'
                r'(?:confirms?|confirmed)\s+(?:a\s+|new\s+)?(?:breach|exploit|hack)\b)')
PAST_CASE = (r'\b(?:(?:real|past|previous|prior|earlier|old|historic(?:al)?)\s+(?:[\w-]+\s+){0,2}'
             r'(?:cases?|incidents?|hacks?|attacks?|thefts?)|case stud(?:y|ies)|simulat\w*|mock|re-?enact\w*)\b')


def training_or_event_only(item):
    """Training/workshop/partnership news that only discusses incidents.

    The same item still keeps the safety path when it reports a concrete new
    action (an amount frozen/seized/recovered, a confirmed breach, halted
    withdrawals), unless it says that case is an older or simulated teaching case.
    """
    if not re.search(TRAINING_EVENT, str(item.get('title', '')), re.I):
        return False
    if current_safety_evidence(item):
        return False
    body = text(item)
    if re.search(PAST_CASE, body, re.I) or re.search(HISTORY, body, re.I):
        return True
    return not re.search(FRESH_ACTION, body, re.I)


# 2026-11-27 覆核：功能報導（Tether 凍結要幾年才追得回）、事後檢討（Bybit postmortem）、
# 合作（日本資安組織找 SEAL）、監管引用舊駭案（英國 FCA DeFi 規則）都被當【重大快訊】。
# 資安字眼只是背景時不走重大快訊，但仍可進每日整理（auto.selection_reason 不用分數擋掉）。
# 標題本身寫到新事故或直接服務影響（被駭、資金被盜、暫停／恢復提款）照舊走重大快訊；
# 合作、「幾週後」這兩類另照培訓／收購前例：同篇有具體新處置或新損失就照舊。
_AMOUNT = r'\$\s?\d[\d,.]*\s*(?:[mbk]|mn|bn|million|billion)?'
_INCIDENT_NOUN = r'(?:hacks?|exploits?|breach(?:es)?|attacks?|thefts?|heists?)'
OLD_INCIDENT_CLAUSE = (r'\b(?:(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|several|a few|few|many)\s+)?'
                       r'(?:weeks?|months?|years?)\s+(?:after|since|following)\s+[^,;:!?]*')
FEATURE_STORY = (r"\bpost-?mortems?\b|\byou won't\b|\bcan take (?:days|weeks|months|years)\b|"
                 r"\bhere's (?:what|how|why)\b|\bwhat (?:we know|it means|to know|went wrong)\b|\blessons?\b|"
                 r"^\s*inside\b|\banatomy of\b|\bdeep dive\b")
TIME_AFTER_INCIDENT = (r"\b(?:(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|several|a few|few|many)\s+)?"
                       r"(?:weeks|months|years)\s+(?:after|since|following)\s+(?:(?:a|an|the|its|their)\s+)?"
                       r"(?:[\w$.,'-]+\s+){0,4}?" + _INCIDENT_NOUN + r"\b|\b(?:weeks|months|years)\s+later\b")
PARTNERSHIP = (r"\b(?:taps|tapped|tapping)\b(?!\s+into)|\benlist(?:s|ed)?\b|\bcollaborat\w*|\balliances?\b|"
               r"\bjoin(?:s|ed)?\b(?!\s+forces)|\bintegrat(?:es|ed)\b|\bselects?\b|\bappoint(?:s|ed)?\b|\bhire[sd]?\b")
REGULATOR = (r'\b(?:regulators?|watchdogs?|supervisors?|lawmakers?|legislators?|parliament|congress|senate|senators?|'
             r'ministry|ministers?|government|FCA|SEC|CFTC|J?FSA|ESMA|MAS|FINMA|BaFin|OCC|FSC|central bank)\b')
POLICY_WORK = (r'\b(?:rules?|rulebook|regulations?|regulatory|framework|bills?|laws?|legislation|guidance|guidelines|'
               r'consultation|oversight|crackdown|standards?|requirements?|regime|licen[cs]\w*|reforms?)\b')
CITES_INCIDENT = (r'\b(?:cites?|cited|citing|after|following|in (?:the )?wake of|amid|over|in response to|prompted by|'
                  r'spurred by|points? to)\b.{0,60}\b' + _INCIDENT_NOUN + r'\b')
FRESH_TITLE = (r"\b(?:hacked|exploited|drained|breached|compromised|looted)\b|"
               r"\b(?:hackers?|attackers?|exploiters?|thieves|scammers?)\s+(?:drain|steal|stole|siphon|loot|empt)\w*|"
               r"\b(?:drains?|steals?|stole|siphon(?:s|ed)?)\s+(?:about\s+|over\s+|nearly\s+|more than\s+)?\$\s?\d|"
               r"\bsuffer(?:s|ed|ing)?\s+(?:an?\s+)?(?:" + _AMOUNT + r"\s+)?(?:hack|exploit|breach|attack)|"
               + _AMOUNT + r"\s+(?:in\s+[\w-]+\s+)?(?:stolen|drained|lost|siphoned)\b|"
               r"\b(?:loses?|lost)\s+(?:about\s+|over\s+|nearly\s+|more than\s+)?\$|"
               r"\bconfirms?\s+(?:an?\s+|new\s+)?(?:breach|hack|exploit|attack|security incident)|"
               r"\bnew\s+(?:[\w-]+\s+)?(?:hack|exploit|breach|attack|vulnerability)\b|"
               r"\b(?:halt|suspend|paus|freez|froze|stop|disabl)\w*\s+(?:(?:all|its|some|customer|user)\s+)*(?:[\w-]+\s+)?(?:withdrawals?|deposits?)\b|"
               r"\b(?:withdrawals?|deposits?)\s+(?:(?:are|were|was|have been|has been|remain|remains|now|temporarily)\s+)*"
               r"(?:halted|suspended|paused|frozen|stopped|disabled)\b|"
               r"\b(?:resum|restor|reopen|re-?enabl|reinstat)\w*\s+(?:(?:all|full|its|some|customer|user)\s+)*(?:[\w-]+\s+)?withdrawals?\b|"
               r"\bwithdrawals?\s+(?:[\w-]+\s+){0,3}?(?:resum|restor|reopen)\w*")


def past_year_incident(item):
    """The incident named in the item is dated to a year before publication (or now)."""
    try:
        year = published_time(item['published']).year
    except (KeyError, TypeError, ValueError, AttributeError):
        # Feed-time category checks pass only text; a fresh item is published about now.
        from datetime import datetime, timezone
        year = datetime.now(timezone.utc).year
    for match in re.finditer(r"\b(20\d{2})(?:'s)?\s+(?:[\w$.,-]+\s+){0,3}?" + _INCIDENT_NOUN + r"\b|"
                             r"\b" + _INCIDENT_NOUN + r"\s+(?:[\w-]+\s+){0,2}?(?:in|of|from|during)\s+(20\d{2})\b",
                             text(item), re.I):
        if int(match[1] or match[2]) < year:
            return True
    return False


def security_context_only(item):
    """Security words, but no new incident or direct service impact in the item.

    Features/explainers, postmortems, regulators citing a past hack and past-year
    incidents: the headline subject decides, summary background does not.
    Partnerships and "weeks after the hack" stories follow the training and
    acquisition precedents (concrete new action/loss in the item keeps safety).
    Training and acquisition items themselves keep their precedent rules.
    """
    title = str(item.get('title', '')).replace('’', "'")
    body = text(item).replace('’', "'")
    if not re.search(INCIDENT + '|' + r'\b(?:hacks?|heists?|security)\b', body, re.I):
        return False
    if training_or_event_only(item) or acquisition_with_only_old_incident(body) or current_safety_evidence(item):
        return False
    current = re.sub(OLD_INCIDENT_CLAUSE, ' ', title, flags=re.I)
    if re.search(FRESH_TITLE, current, re.I) or re.search(WITHDRAWALS_RESTORED, current, re.I):
        return False
    regulatory = re.search(REGULATOR, title, re.I) and (re.search(POLICY_WORK, title, re.I) or re.search(CITES_INCIDENT, title, re.I))
    if re.search(FEATURE_STORY, title, re.I) or regulatory:
        return True
    if past_year_incident(item) and not re.search(FRESH_ACTION, title, re.I):
        return True
    if re.search(PARTNERSHIP, title, re.I):
        return not re.search(FRESH_ACTION, body, re.I)
    if re.search(TIME_AFTER_INCIDENT, title, re.I):
        return only_old_incident(body, TIME_AFTER_INCIDENT)
    return False


def commentary_only(item):
    """Market opinions and hypothetical fallout are not fresh security incidents."""
    title, body = str(item.get('title', '')), text(item)
    opinion = re.search(
        r'^\s*(?:morning minute|opinion|commentary)\s*[:：]|'
        r'\bcalls?\b.{0,65}\b(?:bullish|bearish)\b|'
        r'\b(?:ceo|executive)\s+says\b.{0,70}\bmust prove\b.{0,70}\bsurvive a hack\b|'
        r'\bhack\s+is\b.{0,20}\bcyber war\b|'
        r'\braises? questions\b.{0,50}\b(?:wallet|security|risk controls)\b|'
        r'\bwarns?\s+of\s+more\b.{0,50}\b(?:hacks?|attacks?)\b|'
        r'\basks?\b.{0,75}\bhow\b.{0,70}\b(?:hack|attack)\b.{0,25}\bwould\b',
        title, re.I)
    if not opinion:
        return False
    progress = re.search(
        r'\b(?:new|active|ongoing)\s+(?:(?:exchange|wallet|crypto)\s+)?(?:hack|exploit|attack|breach|vulnerability)\b|'
        r'\b(?:confirms?|confirmed)\s+(?:a\s+|new\s+)?(?:breach|exploit|hack)\b|'
        r'\b(?:loss(?:es)?|victims?)\s+(?:estimate\s+|count\s+)?(?:rise\w*|revis\w*|increas\w*|updat\w*)\b|'
        r'\b(?:additional|more|new)\s+(?:victims?|users?|wallets?|accounts?)\b|'
        r'\b(?:withdrawals?|deposits?)\s+(?:resum\w*|halt\w*|suspend\w*)\b|'
        r'\b(?:recall\w*|reimburse\w*|compensat\w*|recover\w*|freez\w*|froze|seiz\w*)\s+(?:\$|funds?\b|assets?\b|victims?\b|users?\b)|'
        r'\b(?:fbi|police|authorities)\s+(?:begins?|launch\w*|open\w*)\s+(?:an?\s+)?investigat',
        body, re.I)
    return not (progress or current_safety_evidence(item))


def retrospective(item):
    title = str(item.get('title', ''))
    period = re.search(r'\b(?:q[1-4]|quarter(?:ly)?|annual|year.end|year.in.review)\b', title, re.I)
    review = re.search(r'\b(?:reports?|reviews?|recaps?|losses|hacks|exploits|statistics|total|push)\b', title, re.I)
    historical = bool(re.search(HISTORY, title, re.I) or (period and review))
    return historical and not current_safety_evidence(item)


# 2026-12-06 本人選「照建議改」：下面三種加密新聞不再發成快訊，改進每天 20:00 整理。
# 1. 專題／評論／教學網址不是當下發生的事（例：12/2 Cointelegraph /features/ 回顧 2025 年 Bybit 事件）。
FEATURE_PATH = r'^https?://[^/]+/(?:[^/?#]+/)*(?:features?|magazine|opinion|explained|learn|research|podcasts?|consensus-magazine|sponsored)/'

# 2. 「breaches ... liquidation levels」是價格跌破某個價位，不是資安破口（例：12/5 川普媒體貸款清算線）。
PRICE_LEVEL_BREACH = (r'\bbreach(?:es|ed|ing)?\s+(?:\$\s?[\d,.]+\s*[kmb]?\b|'
                      r'(?:(?:the|its|a|key|estimated|critical|major|loan|margin|price|psychological)\s+){0,4}'
                      r'(?:liquidation|support|resistance|price|levels?|range|thresholds?|mark|barrier)\b)')

# 3. 已發生的詐騙／竊盜被起訴、逮捕、判刑是司法進度，沒有要讀者馬上處理的資產狀況
#    （例：12/5 冒充 Coinbase 客服詐騙被起訴，被標成紅色「交易所重大事件」）。提款暫停、新攻擊、凍結追回照舊。
PROSECUTION = r'\b(?:charged|charges|indicted|indictment|arrested|arrests?|pleads? guilty|pleaded guilty|sentenced|convicted|extradited|jailed)\b'
FRAUD = r'\b(?:fraud\w*|scam\w*|theft|thefts|stole|stolen|steal\w*|impersonat\w*|phishing|hack\w*|launder\w*)\b'
LIVE_SAFETY = (r'\b(?:withdrawals?|deposits?)\s+(?:(?:are|were|remain|has been|have been)\s+)?(?:halt\w*|suspend\w*|paus\w*)\b|'
               r'\b(?:new|active|ongoing)\s+(?:exploit|attack|breach|scam|phishing|campaign)\b|'
               r'\b(?:froze|frozen|freez\w*|seiz\w*|recover\w*|return\w*|reimburs\w*)\s+'
               r'(?:about\s+|over\s+|more than\s+|nearly\s+)?(?:\$|funds?\b|assets?\b|users?\b|victims?\b)')


# 4. 標題尾巴只丟一個人名（, adds Nikita Bier）、摘要也沒說他是誰，中文讀者看不懂（12/4 幣圈整理第 01 則）。
#    翻成中文時拿掉這一段；摘要有寫到這個人就照原標題翻。英文原標題、去重與編號都不變。
TRAILING_PERSON = (r',\s*(?:and\s+)?(?:adds|hires|taps|names|appoints|welcomes|onboards|brings on)\s+'
                   r'((?:[A-Z][a-z]+|[A-Z]\.)(?:\s+(?:[A-Z][a-z]+|[A-Z]\.)){1,2})\s*$')


def translation_title(item):
    title = str(item.get('title', ''))
    match = re.search(TRAILING_PERSON, title)
    if match and match.group(1).split()[-1] not in str(item.get('summary', '')):
        return title[:match.start()].rstrip()
    return title


def feature_article(item):
    return bool(re.search(FEATURE_PATH, str(item.get('url') or ''), re.I))


def without_price_breach(value):
    return re.sub(PRICE_LEVEL_BREACH, ' ', str(value), flags=re.I)


def prosecution_only(item):
    title = str(item.get('title', ''))
    if not (re.search(PROSECUTION, title, re.I) and re.search(FRAUD, title, re.I)):
        return False
    return not re.search(LIVE_SAFETY, text(item), re.I)


def event_kind(item):
    """One shared urgency decision; background keywords cannot bypass review."""
    title = str(item.get('title', ''))
    if feature_article(item) or prosecution_only(item):
        return 'ordinary'
    if commentary_only(item):
        return 'ordinary'
    if retrospective(item):
        return 'retrospective'
    if safety_candidate(item):
        return 'safety'
    if re.search(EXPLAINER, title, re.I):
        return 'ordinary'
    decision = re.search(r'\b(?:approves?|approved|rejects?|rejected|enacted|court orders|files for bankruptcy)\b', title, re.I)
    authority = re.search(r'\b(?:sec|regulator|court|etf|exchange|law|bill)\b', title, re.I)
    return 'decision' if decision and authority else 'ordinary'


def verified_security_explainer(item):
    """Only the checked full title+summary; changed facts retain normal review."""
    value = re.sub(r"\s+", " ", text(item)).strip().casefold()
    return hashlib.sha256(value.encode()).hexdigest() == 'f09a8b484282307376946d0ae23a8f041311c2b1b8728b02815159ce9973026a'


def safety_candidate(item):
    """Protect current asset-safety candidates before generic relevance/exclusions."""
    title, body = str(item.get('title', '')), text(item)
    if verified_security_explainer(item):
        return False
    if commentary_only(item):
        return False
    if verified_etf_flow_reaction(item):
        return False
    if acquisition_with_only_old_incident(body):
        return False
    if training_or_event_only(item) or security_context_only(item):
        return False
    if retrospective(item) or (re.search(EXPLAINER, title, re.I) and not current_safety_evidence(item)):
        return False
    if feature_article(item) or prosecution_only(item):
        return False
    # 價格「跌破」某個價位用的 breach 不算資安破口；同一則還有真的駭客事件照舊判斷。
    title_incident, body_incident = without_price_breach(title), without_price_breach(body)
    if not re.search(INCIDENT, title_incident, re.I) and not re.search(r'\b(?:pull|recall|halt\w*|suspend\w*|paus\w*|resellers?)\b', title_incident, re.I):
        return False  # A background attack mentioned in a tax story is not a new incident.
    return bool(re.search(ASSET_CONTEXT, body, re.I) and re.search(INCIDENT, body_incident, re.I)
                and re.search(ACTION, body_incident, re.I))


def review_reason(item):
    if not safety_candidate(item):
        return None
    if not item.get('official'):
        return '媒體資安候選，尚未由直接官方來源核對'
    if re.search(r'\b(?:suspected|alleged|unconfirmed|rumou?r|may|could|potential|possibly)\b', text(item), re.I):
        return '官方內容仍含未確認範圍，先核對再發布'
    from notification_quality import digest_exclusion_reason
    if digest_exclusion_reason(item):
        return '資安公告中文內容未核對，保留原文等待確認'
    return None


def entity(value):
    matches = []
    for key, variants in ALIASES.items():
        for variant in variants:
            match = re.search(rf'\b{re.escape(variant)}\b', value, re.I)
            if match:
                matches.append((match.start(), key))
    return min(matches)[1] if matches else None


def stage(value):
    if re.search(r"\b(?:not|never|yet to|hasn't|haven't|wasn't|weren't)\s+(?:been\s+)?recovered\b", value, re.I):
        return 'recovery_pending'
    for name, pattern in (
        ('recovered', r'\b(?:recovered|funds returned|repaid|compensated)\b'),
        ('resumed', r'\b(?:resumes?|resumed|restores?|restored|resolved|reopens?|reopened)\b'),
        ('cancelled', r'\b(?:cancelled|canceled|rejects?|rejected|blocks?|blocked|denied)\b'),
        ('completed', r'\b(?:completed|completes|closes acquisition|closed acquisition|finalized)\b'),
        ('approved', r'\b(?:approved|approves|approval granted)\b'),
        ('halted', r'\b(?:halt(?:ed|s)?|suspend(?:ed|s)?|paus(?:ed|e)|recall|pull devices)\b'),
    ):
        if re.search(pattern, value, re.I):
            return name
    return 'reported'


def first_swiss_retail_bitcoin_approval(item):
    """Only the two unqualified descriptions of Switzerland's first retail approval."""
    title = str(item.get('title', '')).replace('’', "'").strip()
    patterns = (
        r"FINMA approves Switzerland's first Bitcoin (?:ETF|exchange-traded fund) for retail investors",
        r"Swiss Regulator Approves (?:Switzerland's )?First Retail Fund That Holds Bitcoin Directly",
    )
    return any(re.fullmatch(pattern, title, re.I) for pattern in patterns)


def swiss_approval_has_unresolved_update(item):
    """A product identity or material development needs its own review."""
    summary = str(item.get('summary', ''))
    if re.search(r'\b(?:new|updated|revised|amended|additional|another|second|third|launch\w*|'
                 r'list(?:ed|ing|s)?|start\w*|begin\w*|trad(?:e|ing)|conditional|subject to|pending|'
                 r'effective|withdraw\w*|cancel\w*|revok\w*|halt\w*|suspend\w*|tighten\w*|'
                 r'restrict\w*|lift\w*|issuer|issued by|managed by|fund named|fund called|ticker)\b',
                 summary, re.I):
        return True
    # 未知發行人／基金專名不能因相同監管機關而被吞掉。
    names = set(re.findall(r'\b[A-Z][A-Za-z0-9]+\b', summary))
    return bool(names - {'The', 'Swiss', 'FINMA', 'Bitcoin', 'ETF', 'ETFs'})


def event_key(item):
    """Narrow high-confidence event keys; unsupported events use guarded title overlap."""
    title, body = str(item.get('title', '')), text(item)
    if first_swiss_retail_bitcoin_approval(item):
        return 'swiss_first_retail_approval', 'finma', 'btc'
    actor = entity(title) or entity(body)
    if not actor:
        return None
    # 僅合併同一 Circle 市場擴張計畫；不同數量、區域或落地進展保留。
    if (actor == 'circle' and re.search(r'\b(?:plans?|planning|looking to enter|aims?|seeks?)\b', title, re.I)
            and not re.search(r'\b(?:approved|approval|authorization|licen[cs]e|launch(?:ed|es)?|entered|enters|completed)\b', body, re.I)):
        count = re.search(r'\b(\d+)\s+(?:(?:new|emerging|developing|and)\s+)*markets\b', body, re.I)
        regions = {name for name, pattern in (
            ('southeast_asia', r'\bsouth(?:east| east) asia\b'),
            ('latin_america', r'\blatin americ(?:a|an)\b'),
            ('africa', r'\bafrica\b'),
            ('middle_east', r'\bmiddle east\b'),
        ) if re.search(pattern, body, re.I)}
        if count and regions:
            return 'market_expansion', actor, count.group(1) + ':' + '+'.join(sorted(regions))
    if re.search(r'\b(?:opens?|unlocks?|expands?|launch(?:es)?|offers?)\b', title, re.I) and re.search(r'\btrading\b', title, re.I):
        assets = set(re.findall(r'\b(?:bitcoin|btc|ether|ethereum|eth|usdt|usdc|rlusd)\b', title.lower()))
        assets = {'btc' if a == 'bitcoin' else 'eth' if a in {'ether', 'ethereum'} else a for a in assets}
        if assets:
            return 'trading', actor, '+'.join(sorted(assets))
    # Require a transaction verb paired with its target, not a bare company mention.
    deal = re.search(r'(?i:\b(?:buy|buys|buying|acquire[sd]?|acquiring|acquisition of)\s+(?:(?:Lithuania[’\']s|Lithuanian|the)\s+)?)([A-Z][\w-]+(?:\s+Bank)?)', body)
    if deal and re.search(r'\b(?:buy|acquir\w*|deal)\b', title, re.I):
        target = deal.group(1).lower()
        if target not in {'bitcoin', 'btc', 'ethereum', 'ether', 'eth', 'sol', 'xrp', 'eu', 'us'}:
            return 'acquisition', actor, target
    if re.search(r'\b(?:withdrawals?|deposits?)\b', title, re.I) and re.search(r'\b(?:halt\w*|suspend\w*|paus\w*|resum\w*|restor\w*|unavailable)\b', title, re.I):
        service = 'withdrawals' if re.search(r'\bwithdrawals?\b', title, re.I) else 'deposits'
        return 'service', actor, service
    if re.search(INCIDENT, title, re.I):
        if re.search(r'\b(?:devices?|implants?|resellers?|firmware|hardware wallet|supply.chain|tamper)\b', body, re.I):
            return 'security', actor, 'device'
        return 'security', actor, 'incident'
    if re.search(r'\b(?:adds?|buys?|bought|purchases?|scoops? up|accumulat\w*)\b', title, re.I):
        asset = 'btc' if re.search(r'\b(?:bitcoin|btc)\b', title, re.I) else 'eth' if re.search(r'\b(?:ether|ethereum|eth)\b', title, re.I) else None
        if asset and actor in {'strategy', 'bitmine'}:
            return 'purchase', actor, asset
    return None


def measures(value):
    """Keep units and currencies. Quantities in unrelated summaries never erase updates."""
    scales = {'billion': 1e9, 'million': 1e6, 'thousand': 1e3, 'b': 1e9, 'm': 1e6, 'k': 1e3}
    found = set()
    for currency, number, scale, unit in re.findall(
        r'(?<![\w.])([$€£]?)\s*(\d[\d,]*(?:\.\d+)?)\s*(billion\b|million\b|thousand\b|[bmk]\b)?\s*(%|btc\b|bitcoin\b|eth\b|ether\b|usd\b|eur\b)?', value, re.I
    ):
        if not (currency or scale or unit):
            continue
        amount = float(number.replace(',', '')) * scales.get(scale.lower(), 1)
        denomination = currency or {'bitcoin': 'btc', 'ether': 'eth', 'usd': '$', 'eur': '€'}.get(unit.lower(), unit.lower()) or 'count'
        found.add((denomination, amount))
    return found


def dated_terms(value):
    return set(re.findall(r'\b(?:20\d{2}|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+\d{1,2}|q[1-4])\b', value.lower()))


def progress_terms(value):
    return {name for name, pattern in (
        ('conditional', r'\b(?:subject to|pending regulatory|if approved)\b'),
        ('authorization', r'\b(?:won|secured|obtained)\b.{0,45}\b(?:approval|authorization|licen[cs]e)\b'),
        ('confirmed_loss', r'\b(?:confirmed loss|losses confirmed|confirmed.*stolen)\b'),
        ('suspected', r'\b(?:suspected|alleged|unconfirmed)\b'),
        ('new_restriction', r'\b(?:withdrawals? (?:halted|suspended)|devices? recalled)\b'),
    ) if re.search(pattern, value, re.I)}


def scope_terms(value):
    tokens = set(re.findall(r'\b(?:btc|bitcoin|eth|ether|ethereum|solana|usdt|usdc|europe|asia|germany|france|japan|korea|us|uk|uae|retail clients|new firmware|additional users|all users|all chains|spreads? to)\b', value.lower()))
    normalized = {'bitcoin': 'btc', 'ethereum': 'eth', 'ether': 'eth'}
    tokens = {normalized.get(v, v) for v in tokens}
    tokens.update(re.findall(r'\b\d[\d,]*\s+(?:users|wallets|devices|markets|countries)\b', value.lower()))
    return tokens


WITHDRAWAL_PHASE_SOURCE_PAIRS = frozenset(('3cb5f832a5bc6e4f95aebadd610b972849523c36dc806b7ce8d328a1b0f7f964', '832cc66370496e3ec7977497d5ac19aade0b657aa8ad4b4785b96ab31473bc88'))


def same_verified_withdrawal_phase(left, right):
    """The two checked first-phase reports only; changed details never match."""
    fingerprints = {hashlib.sha256(re.sub(r'\s+', ' ', text(row)).strip().casefold().encode()).hexdigest()
                    for row in (left, right)}
    return fingerprints == WITHDRAWAL_PHASE_SOURCE_PAIRS


# 2026-11-27 幣安駭案四週後提款全面恢復，Cointelegraph／CoinDesk／Decrypt 各推一張重大快訊
# （措辭不同、6.3B 與 6.4B）。同一主體＋「提款全面恢復」里程碑在 36 小時內只算一件事，
# 後到的報導併入來源或略過。分批、部分幣種、計畫／尚未、再次暫停都不算，回到原本的嚴格比對。
MILESTONE_WINDOW = timedelta(hours=36)
WITHDRAWALS_RESTORED = (
    r"\b(?:resum|restor|reopen|re-?enabl|reinstat)\w*\s+(?:(?:all|full|its|customer|user|client)\s+)*withdrawals?\b|"
    r"\bwithdrawals?\s+(?:(?:are|is|were|have|has|been|now|fully|all)\s+)*(?:resum\w*|restor\w*|reopen\w*|back online)\b|"
    r"\b(?:lift|end|clos)\w*\s+(?:(?:all|its|the|full|remaining)\s+)*withdrawal\s+(?:suspensions?|halts?|pauses?|freezes?|restrictions?)\b|"
    r"\bwithdrawal\s+(?:suspensions?|halts?|pauses?|freezes?)\s+(?:(?:is|are|has|have|been|now|fully)\s+)*(?:over|ended|ends|lifted)\b|"
    r"\bcomplet\w*\s+(?:(?:its|the)\s+)?withdrawal\s+(?:recovery|restoration|reopening)\b")
PARTIAL_OR_PENDING = (
    r"\b(?:bitcoin|btc|ether|eth|ethereum|usdt|usdc|solana|sol|xrp|bnb|tokens?|coins?|networks?|chains?|"
    r"some|select(?:ed)?|certain|partial(?:ly)?|phases?|phased|first|second|third|initial|more|additional|"
    r"gradual(?:ly)?|cash|fiat|begins?|starts?|starting|no|not|never|yet|plans?|planning|planned|will|would|"
    r"expects?|expected|aims?|set to|delay\w*|postpon\w*|could|may|might|soon|timeline|when|if|again)\b|"
    r"\b(?:halt|suspend|paus|freez|froze)\w*\s+(?:(?:all|its|some)\s+)?(?:[\w-]+\s+)?withdrawals?\b|"
    r"\bto\s+(?:resume|restore|reopen|lift|end)\b|\?")
MILESTONE_STOP = {'The', 'A', 'An', 'After', 'All', 'Full', 'Fully', 'Crypto', 'Exchange', 'Exchanges', 'Breaking',
                  'Report', 'Update', 'Exclusive', 'Major', 'New', 'UK', 'US', 'EU', 'Bitcoin', 'Ethereum',
                  'Withdrawal', 'Withdrawals', 'Customer', 'Customers', 'User', 'Users', 'Its', 'It', 'This'}


def withdrawal_milestone(row):
    """('withdrawals_restored', subject) when a title reports all withdrawals back, else None."""
    title = str(row.get('title') or '').replace('’', "'")
    if not re.search(WITHDRAWALS_RESTORED, title, re.I) or re.search(PARTIAL_OR_PENDING, title, re.I):
        return None
    subject = entity(title) or next((w.lower() for w in re.findall(r"\b[A-Z][A-Za-z0-9.]+\b", title)
                                     if w not in MILESTONE_STOP), None)
    return ('withdrawals_restored', subject) if subject else None


def same_service_milestone(left, right):
    """Several outlets reporting one completed restoration; background hack size may be rounded."""
    a = withdrawal_milestone(left)
    if not a or a != withdrawal_milestone(right):
        return False
    try:
        if abs(published_time(left['published']) - published_time(right['published'])) > MILESTONE_WINDOW:
            return False
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    from crypto_news_notifier import money_amounts
    x, y = money_amounts(left.get('title', '')), money_amounts(right.get('title', ''))
    # $6.3B vs $6.4B is one hack; $49M vs $6.3B is not.
    return not (x and y and not any(abs(p - q) <= 0.1 * max(p, q) for p in x for q in y))


def equivalent(left, right, fallback=None):
    """Only suppress near-time repeats; changes of stage/amount/conditions stay visible."""
    if left.get('published') and right.get('published'):
        if abs(published_time(left['published']) - published_time(right['published'])) > timedelta(hours=24):
            return False
    a, b = str(left.get('title', '')), str(right.get('title', ''))
    from content_interpretation import same_structured_event, declared_conflict
    if declared_conflict(left,right):
        return False
    if same_structured_event(left,right):
        return True
    if same_victim_episode(left, right) or same_verified_withdrawal_phase(left, right):
        return True
    key_a, key_b = event_key(left), event_key(right)
    # A known mismatch must not be overridden by a bag-of-words fallback.
    if (key_a or key_b) and key_a != key_b:
        return False
    if not key_a:
        # Similar wording from distinct agencies/companies is not one event.
        if entity(a) != entity(b):
            return False
        stop = {'The', 'A', 'An', 'After', 'Before', 'New', 'Major', 'Crypto', 'Bitcoin', 'Ethereum'}
        def named_subject(value):
            return next((word for word in re.findall(r'\b[A-Z][A-Za-z0-9]+\b', value) if word not in stop), None)
        if named_subject(a) != named_subject(b):
            return False
    if key_a and key_a[0] == 'swiss_first_retail_approval':
        if any(swiss_approval_has_unresolved_update(row) for row in (left, right)):
            return False
    if stage(text(left)) != stage(text(right)):
        return False
    if key_a and key_a[0] == 'market_expansion':
        x, y = scope_terms(text(left)), scope_terms(text(right))
        assets = {'btc', 'eth', 'solana', 'usdt', 'usdc', 'eurc', 'rlusd'}
        # 同一狹義計畫可補齊缺省的幣種名稱，明確矛盾的幣種仍保留新件。
        explicit = [set(re.findall(r'\b(?:usdc|usdt|eurc|rlusd)\b', text(row), re.I)) for row in (left, right)]
        explicit = [{v.lower() for v in group} | (scope & assets) for group, scope in zip(explicit, (x, y))]
        if x - assets != y - assets or (explicit[0] and explicit[1] and explicit[0] != explicit[1]):
            return False
    if key_a and key_a[0] in {'security', 'service', 'trading'} and scope_terms(text(left)) != scope_terms(text(right)):
        return False
    for extract in (measures, dated_terms, progress_terms):
        # For acquisitions a bank's total assets in a summary are not deal price.
        def evidence(row, title):
            if key_a and key_a[0] == 'acquisition' and extract is measures:
                price = re.findall(r'\b(?:deal|transaction|acquisition|purchase)\s+(?:price|valued|worth|for|at|value)[^.]{0,90}', str(row.get('summary', '')), re.I)
                return title + ' ' + ' '.join(price)
            return text(row)
        x, y = extract(evidence(left, a)), extract(evidence(right, b))
        if x != y:
            if key_a and key_a[0] == 'acquisition' and extract in (dated_terms, progress_terms) and (not x or not y):
                # Missing timeline/conditions may be complementary reporting. The merger
                # retains the fuller context; conflicting explicit terms stay separate.
                continue
            # Missing evidence is not evidence that numbers/conditions agree.
            if key_a and key_a[0] == 'purchase' and extract is measures:
                # A source may express purchase size in dollars instead of coins.
                common = {u for u, _ in x} & {u for u, _ in y}
                if all({n for u, n in x if u == unit} == {n for u, n in y if u == unit} for unit in common):
                    continue
            return False
    if key_a:
        return True
    return bool(fallback and fallback(a, b))


def member_ids(item):
    return list(dict.fromkeys([item['id'], *item.get('merged_ids', [])]))


def same_victim_episode(left, right):
    """One source-qualified scammer profile, never global amount tolerance."""
    bodies = [text(left), text(right)]
    if any(not re.search(r'\bChainalysis\b', b, re.I) or
           not re.search(r'\b(?:scammer|fraudster)\b', b, re.I) or
           not re.search(r'\bLedger\w*\b', b, re.I) or
           not re.search(r'\b(?:fake online jobs|task scam|fake product sales)\b', b, re.I) or
           re.search(r'\b(?:another|second|additional|different) (?:scammer|fraudster|victim)\b', b, re.I)
           for b in bodies):
        return False
    if left.get('published') and right.get('published') and abs(
        published_time(left['published']) - published_time(right['published'])) > timedelta(hours=24):
        return False
    if any(extract(bodies[0]) != extract(bodies[1]) for extract in (stage, progress_terms, dated_terms)):
        return False
    # Actual service actions and changed incident scope always remain visible.
    if any(re.search(r'\b(?:recall\w*|halt\w*|resum\w*|additional users|new vulnerability|losses? (?:rise|rises|revised))\b', b, re.I) for b in bodies):
        return False
    amounts = [{n for u, n in measures(b) if u == '$'} for b in bodies]
    if any(len(a) != 1 for a in amounts):
        return False
    x, y = next(iter(amounts[0])), next(iter(amounts[1]))
    if x == y:
        return True
    for rounded, precise, body in ((x, y, bodies[0]), (y, x, bodies[1])):
        if re.search(r'\b(?:almost|nearly|close to)\s+\$?\s*5\s*(?:million|m)\b', body, re.I):
            if rounded == 5_000_000 and 4_500_000 <= precise < 5_000_000:
                return True
    return False


def history_row(item, now):
    return {k: (v.isoformat() if hasattr(v, 'isoformat') else v)
            for k, v in {**{k: item.get(k, '') for k in ('title', 'summary', 'published', 'url', 'source', 'official', 'event_context')}, 'date': now}.items()}


def review_card(rows, now):
    """Admin-only editorial inbox; original English is intentionally preserved here."""
    lines = []
    for row in rows[:4]:
        safe_title = re.sub(r'[\[\]*`<>]', '', str(row['title']))[:210]
        links = [(row['source'], row['url']), *[(r['source'], r['url']) for r in row.get('related_sources', [])]]
        refs = ' · '.join(f'[{re.sub(r"[\[\]]", "", name)}]({url})' for name, url in links[:3])
        lines.append(f"**{len(lines)+1:02d}｜{safe_title}**\n⚠️ {row['review_reason']}\n🔗 {refs}\n📅 原文：{published_time(row['published']).astimezone(TAIPEI):%Y/%m/%d %H:%M}（台灣）")
    safety = all(safety_candidate(row) for row in rows)
    return {'title': '🛡️ 資安候選待核對｜僅管理員' if safety else '🔎 新聞內容待核對｜僅管理員', 'description': '\n\n'.join(lines),
            'color': 0x7566A5, 'footer': {'text': '候選不等於已確認事件｜未送成員、不占每日五件名額'},
            'fields': [{'name': '🩺 資料狀態', 'value': '🔎 待核對｜僅確認來源有此報導；各項日期、翻譯或事件證據仍須依上列原因核對。', 'inline': False}],
            'timestamp': now.isoformat()}


def short_context(item):
    """Deterministic reading guidance, not generated investment conclusions."""
    from news_entry_audit import greece_context
    checked_tax = greece_context(item)
    if checked_tax:
        return checked_tax
    body = text(item)
    from news_policy_context import policy_context
    policy = policy_context(item)
    if policy:
        return ('📅 政策時程', policy['copy'])
    if retrospective(item):
        return ('📌 回顧範圍', '這是原文所述期間的回顧統計，不能當作剛發生的新攻擊；損失口徑與範圍請對照原報告。')
    if re.search(r'\b(?:aum|assets under management|etf assets)\b', body, re.I):
        return ('📌 閱讀重點', '資產管理規模包含價格變動等因素，不能直接當作新增淨流入，也不等於公司自有資金買幣。')
    key = event_key(item)
    if key and key[0] == 'acquisition':
        if stage(body) in {'completed', 'cancelled'}:
            return None
        context = body + ' ' + ' '.join(item.get('event_context') or [])
        closing = re.search(r'\b(?:expects? to close|expected to close|closing expected|close the acquisition in)\b.{0,45}?\b(20\d{2})\b', context, re.I)
        prefix = f'原文預計{closing.group(1)}年交割；' if closing else ''
        if closing:
            from notification_quality import chinese_points
            if any(closing.group(1) in point for point in chinese_points(item)):
                prefix = ''
        return ('🔎 待確認', prefix + '交易公告不等於已完成交割；實際時程與監管條件請以原公告為準。')
    if re.search(r'\b(?:study|research|report finds|survey)\b', body, re.I):
        return ('📌 閱讀重點', '研究結論須對照樣本、地區與資料期間，不能直接當成即時價格訊號。')
    return None
