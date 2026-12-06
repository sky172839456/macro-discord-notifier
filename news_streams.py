"""Shared event ledger, separate daily budgets; no duplicate cross-channel sends."""
from __future__ import annotations

import os
import re
from datetime import timedelta

FINANCE_SOURCES = (
    {'name': 'CNBC經濟', 'url': 'https://www.cnbc.com/id/20910258/device/rss/rss.html', 'official': False, 'stream': 'finance'},
    {'name': 'CNBC金融', 'url': 'https://www.cnbc.com/id/10000664/device/rss/rss.html', 'official': False, 'stream': 'finance'},
    {'name': 'CNBC科技', 'url': 'https://www.cnbc.com/id/19854910/device/rss/rss.html', 'official': False, 'stream': 'finance'},
    {'name': '聯準會', 'url': 'https://www.federalreserve.gov/feeds/press_all.xml', 'official': True, 'stream': 'finance'},
)
CRYPTO = r'\b(?:bitcoin|btc|ethereum|ether|crypto\w*|stablecoin\w*|tether|usdt|usdc|blockchain|coinbase|binance|bitget|okx|solana|digital assets?)\b'

# Keep the existing topic-matching shape; category-only copy is no longer generated.
TOPICS = (
    ('policy', '🏛️', '政策／利率', r'\b(?:federal reserve|fed|ecb|bank of japan|boj|central bank|treasury|trump|white house|tariffs?|sanctions?|interest rates?|capital controls?)\b',
     r'\b(?:announces?|imposes?|raises?|cuts?|holds?|approves?|signs?|bans?|orders?|enacts?|expands?|hikes?|warns?|signals?|rates?|tariffs?|sanctions?|liquidity)\b',
     ''),
    ('banking', '🏦', '銀行／資金', r'\b(?:blackrock|fidelity|jpmorgan|goldman sachs|banks?|credit|financial system|bond market)\b',
     r'\b(?:liquidity|crisis|collapse|bankrupt\w*|rescue|bailout|default\w*|withdrawals?|custody|settlement|launch\w*|stress|funding)\b',
     ''),
    ('technology', '💻', '科技／企業', r'\b(?:nvidia|microsoft|alphabet|google|amazon|meta|tsmc|taiwan semiconductor|tesla|musk|strategy)\b',
     r'\b(?:export (?:ban|controls?|restrictions?)|capital expenditure|capex|spending|investment|debt|financing|acquisition|tariffs?|sanctions?|bitcoin|crypto|digital assets?)\b',
     ''),
    ('energy', '🛢️', '能源／地緣', r'\b(?:oil|opec|energy supply|strait of hormuz|shipping route)\b',
     r'\b(?:supply cut|cuts? output|production cut|disruption|blockade|sanctions?|war|ceasefire|attack)\b',
     ''),
)

# 2026-12-06 本人選「照建議改」：全球錢線放寬到「市場會討論的大事」（巴菲特過世被擋掉才發現）。
# 原本四類不動、先比；新增三類只看標題，避免摘要裡順帶提到的字把雜訊放進來。
PEOPLE = (r'\b(?:warren buffett|buffett|charlie munger|munger|greg abel|elon musk|musk|jensen huang|huang|'
          r'jamie dimon|dimon|tim cook|satya nadella|nadella|sam altman|altman|mark zuckerberg|zuckerberg|'
          r'jeff bezos|bezos|larry fink|ray dalio|dalio|michael saylor|saylor|lisa su|dario amodei|amodei)\b')
FED_PEOPLE = r'\b(?:jerome powell|powell|kevin warsh|warsh|fed chair\w*)\b'
COMPANIES = (r'\b(?:nvidia|microsoft|apple|alphabet|google|amazon|meta|tesla|tsmc|taiwan semiconductor|'
             r'berkshire(?: hathaway)?|openai|anthropic|broadcom|netflix|intel|amd|samsung|walmart|jpmorgan|'
             r'goldman sachs|boeing|spacex|xai|oracle)\b')
NEW_TOPICS = (
    # 人物：過世、交棒、離職、被起訴或調查、出席聽證；「看好」「說」這類評論不算。
    ('people', '👤', '人物動向', PEOPLE,
     r'\b(?:dies|died|death|passes away|passed away|passing|funeral|steps? down|stepping down|resigns?|resigned|'
     r'resignation|retires?|retired|retirement|successor|succeeds?|succession|named (?:ceo|chair\w*|president)|'
     r'ousted|fired|departs?|departure|returns? as|reinstated|testif\w*|testimony|hearing|subpoena\w*|'
     r'investigat\w*|probe|charged|indicted|sued|arrested)\b', ''),
    # 大公司：財報、延遲交財報、納入指數、上市、正式推出、重挫大漲、併購、調查；預告不算。
    ('corporate', '🏢', '企業大事', COMPANIES,
     r'\b(?:earnings|quarterly results|revenue|profit|guidance|beats? estimates|miss(?:es)? estimates|'
     r'10-[qk]|joins? (?:the )?(?:s&p 500|nasdaq-100|nasdaq 100|dow)|index inclusion|ipo|debuts? on|'
     r'(?:market|trading|stock) debut|goes public|'
     r'launch(?:es|ed)?|recalls?|layoffs?|job cuts|antitrust|probe|investigat\w*|fined|lawsuit|sues|sued|'
     r'plunges?|plummets?|tumbles?|soars?|surges?|crash\w*|stock split|buybacks?|acquires?|acquisition|'
     r'merger|takeover|bankrupt\w*)\b', ''),
    # 各國經濟數據：要有數字或明確的升降。美國的 CPI／非農／PCE／PPI／零售／初領／GDP／耐久財／職缺／工業生產已有總經卡。
    ('data', '📊', '經濟數據',
     r'\b(?:inflation|consumer prices|gdp|economy|economic growth|growth|jobs?|payrolls?|unemployment|jobless|'
     r'job openings|retail sales|exports?|imports?|trade (?:surplus|deficit)|pmi|manufacturing|factory (?:activity|output)|'
     r'industrial (?:output|production)|consumer (?:confidence|sentiment)|housing starts|home sales|wages?)\b',
     r'\d|\b(?:eases?|cools?|slows?|rises?|rose|falls?|fell|drops?|jumps?|surges?|plunges?|shrinks?|contracts?|'
     r'expands?|accelerat\w*|decelerat\w*|hits?|highest|lowest|record|unexpectedly|beats?|misses?|tops?|doubles?)\b', ''),
)
TOPICS = TOPICS + NEW_TOPICS
FOREIGN = (r'\b(?:euro ?zone|europe\w*|eu|germany|german|france|french|uk|u\.k\.|britain|british|japan\w*|china|chinese|'
           r'india\w*|south korea\w*|korea\w*|taiwan\w*|australia\w*|canada|canadian|mexico|mexican|brazil\w*|'
           r'switzerland|swiss|turkey|russia\w*|singapore|hong kong|indonesia\w*|vietnam\w*)\b')
US_MACRO_OWNED = (r'\b(?:inflation|consumer prices|cpi|producer prices|ppi|pce|nonfarm|payrolls?|jobs (?:report|market|data|numbers?)|'
                  r'unemployment rate|jobless claims|job openings|jolts|retail sales|gdp|durable goods|'
                  r'industrial (?:output|production))\b')
# 評論、預測、預告、個人隨筆、圖解、勞動力遠期預估不算新聞事件。
NEW_TOPIC_EXCLUDE = (r"^I\b|\bvisuali[sz]ation\b|\bodds\b|\bhere'?s (?:what|why|how)\b|\bwhat (?:it|this|that) means\b|"
                     r"\bteases?\b|\bpodcast\b|\bsees?\b|\bpredicts?\b|\bby 20\d\d\b")


def new_topic(key, actor, action, title):
    if re.search(NEW_TOPIC_EXCLUDE, title, re.I):
        return False
    if key == 'people' and re.search(FED_PEOPLE, title, re.I):
        return True  # 聯準會主席與人選本身就會動市場，不另要求動作字。
    if not (re.search(actor, title, re.I) and re.search(action, title, re.I)):
        return False
    if key == 'data' and not re.search(FOREIGN, title, re.I):
        # 沒寫國家就當美國；總經卡已發的項目不重複，ADP 民間就業不在總經卡裡。
        if re.search(US_MACRO_OWNED, title, re.I) and not re.search(r'\badp\b|\bprivate (?:companies|employers|sector|payrolls)\b', title, re.I):
            return False
    return True


def finance_topic(item):
    title = str(item.get('title', ''))
    body = title + ' ' + str(item.get('summary', ''))
    # Existing macro notifications own release results and standard FOMC cards.
    if re.search(r'\b(?:consumer price index|producer price index|nonfarm payrolls?|jobless claims|personal consumption expenditures|FOMC statement)\b', title, re.I):
        return None
    if re.search(r'\b(?:live updates?|opinion|price prediction|what to watch|stocks? to buy|sponsored|recap|roundup)\b|^(?:why|how|what|can)\b|^(?:analysis|economists):', title, re.I):
        return None
    if re.search(CRYPTO, title, re.I):
        import crypto_news_notifier as news
        category = news.category_for(body)
        if category:
            return {'category': category, 'copy': ''}
    new_keys = {k for k, *_ in NEW_TOPICS}
    for key, icon, label, actor, action, copy in TOPICS:
        if key in new_keys:
            if not new_topic(key, actor, action, title):
                continue
        elif not (re.search(actor, title, re.I) and re.search(action, body, re.I)):
            continue
        if key == 'policy' and not re.search(r'\b(?:rates?|liquidity|tariffs?|sanctions?|capital controls?|balance sheet|monetary policy|quantitative|bond purchases?|repo)\b', body, re.I):
            continue
        if key == 'banking' and re.search(r'\b(?:world bank|imf|international monetary fund)\b', title, re.I):
            continue
        return {'category': {'key': 'finance_' + key, 'icon': icon, 'label': label, 'priority': 'normal', 'keywords': ()}, 'copy': copy}
    return None


# 每日整理排序：政策利率、銀行危機、能源地緣最先；人物過世／交棒／被起訴與聯準會主席其次；
# 數據、科技、企業、人物出席聽證同一級，看時間（例：12/5 Nvidia 延後交季報排在「Nvidia 說黃仁勳作證…」前面）。
FINANCE_RANK = {'finance_policy': 6, 'finance_banking': 6, 'finance_energy': 6, 'finance_people': 4,
                'finance_data': 4, 'finance_technology': 4, 'finance_corporate': 4}
PEOPLE_MAJOR = (r'\b(?:dies|died|death|passes away|passed away|passing|funeral|steps? down|stepping down|resigns?|'
                r'resigned|resignation|retires?|retired|retirement|successor|succeeds?|succession|named (?:ceo|chair\w*|president)|'
                r'ousted|fired|departs?|departure|returns? as|reinstated|charged|indicted|arrested)\b')


def finance_rank(row):
    key = (row.get('category') or {}).get('key')
    title = str(row.get('title', ''))
    if key == 'finance_people' and (re.search(PEOPLE_MAJOR, title, re.I) or re.search(FED_PEOPLE, title, re.I)):
        return 5
    return FINANCE_RANK.get(key, 0)
# 同一主角一天只佔一格（例：Nvidia 延後交季報、黃仁勳聽證同一天只留一則）。
SUBJECT_ALIASES = (
    ('buffett', r'\b(?:warren buffett|buffett|berkshire(?: hathaway)?|greg abel|charlie munger|munger)\b'),
    ('nvidia', r'\b(?:nvidia|jensen huang|huang)\b'), ('tesla', r'\b(?:tesla|elon musk|musk|spacex|xai)\b'),
    ('openai', r'\b(?:openai|sam altman|altman)\b'), ('anthropic', r'\b(?:anthropic|dario amodei|amodei)\b'),
    ('meta', r'\b(?:meta|mark zuckerberg|zuckerberg)\b'), ('microsoft', r'\b(?:microsoft|satya nadella|nadella)\b'),
    ('apple', r'\b(?:apple|tim cook)\b'), ('amazon', r'\b(?:amazon|jeff bezos|bezos)\b'),
    ('jpmorgan', r'\b(?:jpmorgan|jamie dimon|dimon)\b'), ('amd', r'\b(?:amd|lisa su)\b'),
    # 只認聯準會主席與人選本人；標題尾巴「clouding the picture for the Fed」這種背景不算主角。
    ('fed_chair', r'\b(?:jerome powell|powell|kevin warsh|warsh)\b'),
)


def finance_subject(row):
    title = str(row.get('title', ''))
    hits = [(m.start(), name) for name, pattern in SUBJECT_ALIASES for m in [re.search(pattern, title, re.I)] if m]
    other = re.search(COMPANIES + '|' + FOREIGN, title, re.I)
    if other:
        hits.append((other.start(), other.group(0).lower()))
    return min(hits)[1] if hits else None


def finance_digest_rows(rows, history=(), now=None):
    from notification_quality import published_time
    recent = [h for h in history if now and h.get('date') and published_time(h['date']) >= now - timedelta(hours=36)]
    ordered = sorted(rows, key=lambda r: (finance_rank(r), r['published']), reverse=True)
    kept, subjects = [], set()
    for row in ordered:
        subject = finance_subject(row)
        if subject and subject in subjects:
            continue
        # 前一天已發過同一主角、同一件事（標題有兩個以上同樣關鍵字）的後續評論，不再佔一格
        # （例：12/5 已發 Nvidia 延後交季報，12/6「季報延後加深投資人焦慮」不再上）。
        if subject and any(finance_subject(h) == subject and len(twin_tokens(h.get('title')) & twin_tokens(row.get('title'))) >= 3
                           for h in recent):
            continue
        subjects.add(subject)
        kept.append(row)
    return kept


# 幣圈整理：同一主角＋標題有兩個以上同樣的關鍵字＝同一件事，合成一格、多附來源連結（例：12/4 Zcash 量子升級兩家報導）。
TWIN_STOP = {'the', 'and', 'for', 'with', 'from', 'that', 'this', 'into', 'after', 'amid', 'over', 'says', 'said',
             'than', 'more', 'less', 'as', 'its', 'their', 'new', 'due', 'weeks', 'week', 'days', 'day', 'year',
             'bitcoin', 'crypto', 'price', 'prices', 'market', 'markets'}
SUBJECT_STOP = {'The', 'A', 'An', 'After', 'Before', 'New', 'Major', 'Crypto', 'Bitcoin', 'Ethereum', 'Exclusive',
                'How', 'Why', 'What', 'From', 'As', 'In', 'On', 'US', 'U'}


def named_subject(title):
    return next((w for w in re.findall(r'\b[A-Z][A-Za-z0-9]+\b', str(title)) if w not in SUBJECT_STOP), None)


def twin_tokens(title):
    value = re.sub(r'\b(\d+)-([a-z])\b', r'\1\2', str(title).lower())  # 10-Q → 10q
    words = re.findall(r'[a-z0-9]+', value.replace('-', ' '))
    return {re.sub(r's$', '', w) for w in words
            if (len(w) >= 4 or (len(w) >= 3 and re.search(r'\d', w))) and w not in TWIN_STOP}


def same_digest_story(left, right):
    subject = named_subject(left.get('title'))
    if not subject or subject != named_subject(right.get('title')):
        return False
    numbers = [set(re.findall(r'\d+(?:\.\d+)?', str(row.get('title')))) for row in (left, right)]
    if all(numbers) and numbers[0] != numbers[1]:
        return False  # 標題數字不同可能是新進展，照舊分開（同 crypto_news_notifier.similar_title）。
    shared = twin_tokens(left.get('title')) & twin_tokens(right.get('title'))
    return len(shared - {re.sub(r's$', '', subject.lower())}) >= 2


def crypto_digest_rows(rows):
    from news_editorial import member_ids
    kept = []
    for row in rows:
        twin = next((k for k in kept if same_digest_story(k, row)), None)
        if twin is None:
            kept.append(row)
            continue
        merged = dict(twin)
        merged['merged_ids'] = [i for i in dict.fromkeys(member_ids(twin) + member_ids(row)) if i != twin['id']]
        refs, urls = [], {twin.get('url')}
        for ref in [*twin.get('related_sources', []), {'source': row['source'], 'url': row['url']}, *row.get('related_sources', [])]:
            if ref.get('url') and ref['url'] not in urls:
                refs.append(ref)
                urls.add(ref['url'])
        merged['related_sources'] = refs
        kept[kept.index(twin)] = merged
    return kept


def stream_for(item):
    # Direct digital-asset events take one destination even on a finance feed.
    return 'crypto' if re.search(CRYPTO, str(item.get('title', '')), re.I) else item.get('stream', 'crypto')


def categories():
    import crypto_news_notifier as news
    rows = {r['key']: r for r in news.CATEGORIES}
    for key, icon, label, *_ in TOPICS:
        rows['finance_' + key] = {'key': 'finance_' + key, 'icon': icon, 'label': label, 'priority': 'normal', 'keywords': ()}
    return rows


def fetch_finance(material_rows=None, material_audit=None):
    import crypto_news_notifier as news
    rows, statuses = [], []
    for cfg in FINANCE_SOURCES:
        try:
            xml = news.http_text(cfg['url'], attempts=1)
            found = news.parse_feed(xml, cfg)
            rows.extend(found)
            statuses.append((cfg['name'], len(found), None))
            if material_rows is not None:
                # Private topics have their own relevance gate; reuse this fetch,
                # never feed these extra rows to the member news stream.
                from material_inbox import collect_feed
                collect_feed(xml, cfg, material_rows, material_audit)
        except Exception as error:
            statuses.append((cfg['name'], -1, type(error).__name__))
    return rows, statuses


def restore(row):
    from notification_quality import published_time
    row = dict(row)
    row['published'] = published_time(row['published'])
    if isinstance(row.get('category'), str):
        row['category'] = categories()[row['category']]
    return row


def run(now):
    import crypto_news_notifier as news
    import news_auto_recovery as auto
    import slim_policy
    from notification_quality import rank_news, published_time
    from news_editorial import member_ids, history_row
    from market_brief_v2 import remember_news
    destinations = {'crypto': os.getenv('DISCORD_CRYPTO_NEWS_WEBHOOK_URL'),
                    'finance': os.getenv('DISCORD_FINANCE_NEWS_WEBHOOK_URL')}
    if not all(destinations.values()):
        raise RuntimeError('兩類新聞目的地尚未完整設定；未改送其他頻道')
    state = news.load_state()
    from content_contract import record_preflight
    state['content_preflight_status']={'at':now.isoformat(),'checked':0,'passed':0,'held':0,'reasons':{}}
    crypto_material, finance_material, material_parse_audit = [], [], []
    rows, statuses = news.fetch_all(material_rows=crypto_material, material_audit=material_parse_audit)
    financial, finance_status = fetch_finance(material_rows=finance_material, material_audit=material_parse_audit)
    state['content_source_audit'] = {'checked_at': now.isoformat(), 'raw_material_finance': len(finance_material), 'raw_material_crypto': len(crypto_material),
        'private_parsers': material_parse_audit,
        'sources': [{'source': n, 'count': c, 'error': e} for n, c, e in statuses + finance_status]}
    state['finance_source_status'] = [{'source': n, 'count': c, 'error': e} for n, c, e in finance_status]
    if not any(c >= 0 for _, c, _ in finance_status):
        print('警告：本輪金融新聞來源皆暫缺；不宣稱沒有金融事件。')
        if state.get('finance_outage_day') != now.date().isoformat() and os.getenv('DISCORD_LOG_WEBHOOK_URL'):
            try:
                news.send_discord(os.environ['DISCORD_LOG_WEBHOOK_URL'], {
                    'title': '【系統紀錄】 金融新聞來源暫缺',
                    'description': '本輪金融來源皆未成功讀取，系統會自然重試；不能據此認定沒有金融事件。加密與其他通知獨立處理。',
                    'color': 0x7566A5, 'timestamp': now.isoformat()}, '新聞系統｜服務紀錄')
            except Exception:
                pass
            else:
                state['finance_outage_day'] = now.date().isoformat()
    seen = state.setdefault('seen', {})
    # First enablement establishes only the new feed baseline, never replaying it.
    if not state.get('finance_initialized') and any(c >= 0 for _, c, _ in finance_status):
        old_urls = {news.canonical_url(r['url']) for r in rows}
        for row in financial:
            if news.canonical_url(row['url']) not in old_urls:
                seen[row['id']] = now.date().isoformat()
        state['finance_initialized'] = True
    all_rows = rows + financial
    # Private editorial inbox is independent of member gates, budgets and seen.
    try:
        import material_inbox
        material_inbox.run(all_rows + finance_material + crypto_material, state, now, fetch=material_inbox.fetch_feed, send=material_inbox.send_card,
                           persist=lambda: news.save_state(state), enrich=news.translate_title)
    except Exception as exc:
        print(f'素材整理暫未完成（{type(exc).__name__}）；未改送成員，原新聞流程繼續。')
    if not any(c >= 0 for _, c, _ in statuses + finance_status):
        raise RuntimeError('新聞來源皆無法讀取')
    if not state.get('initialized'):
        seen.update({r['id']: now.date().isoformat() for r in all_rows})
        state['initialized'] = True
        news.save_state(state)
        return len(all_rows), 0
    from news_verified_context import keep_history
    history = [r for r in state.get('headline_history', []) if keep_history(r, now)]
    state['headline_history'] = history
    pending = [restore(r) for r in state.get('pending', []) if r['id'] not in seen]
    # One slot per article URL: a source update replaces its older copy (also from retries).
    from news_dedupe import one_version_per_article, repeat_article
    day = now.date().isoformat()
    candidates = one_version_per_article([r for r in all_rows + pending if r['id'] not in seen and r['published'] >= now - timedelta(hours=24)], seen, day)
    ready = rank_news(one_version_per_article(auto.route(slim_policy.merge_pending(candidates), state, now), seen, day))
    # Recovery can remove a retry row. Persist the ready outbox before any send
    # so a Discord failure never loses the only cached copy of that article.
    state['pending'] = [news.serialize_pending(r) for r in ready]
    news.save_state(state)
    sent, immediate_count = 0, 0
    retained = []

    def delivered(group):
        for row in group:
            for identifier in member_ids(row):
                seen[identifier] = now.date().isoformat()
            history.append(history_row(row, now))
            remember_news(state, row, now)

    for row in ready:
        if any(news.same_news_event(row, restore({**h, 'category': row['category']})) for h in history) or repeat_article(row, history):
            for identifier in member_ids(row):
                seen[identifier] = now.date().isoformat()
            continue
        stream = stream_for(row)
        # Finance headlines need an explicit policy/service decision to be urgent.
        urgent = slim_policy.material_news(row) and (stream == 'crypto' or bool(re.search(
            r'\b(?:imposes? tariffs?|enacts?|announces? emergency|bank collapse|capital controls?|halts? withdrawals?)\b', row['title'], re.I)))
        if urgent and immediate_count < news.MAX_IMMEDIATE_PER_RUN:
            card = slim_policy.news_card(row, now=now)
            from notification_quality import time_copy
            _, delayed = time_copy(row['published'], now)
            # 2026-11-15 本人選「推播文字修正」：延後的卡片標題已有「⏳ 延後整理｜」，
            # 分類只用既有標籤，避免「【市場新聞】【重大事件整理】延後整理｜」三層疊在一起。
            prefix = ('【金融新聞】 ' if stream == 'finance' else '【市場新聞】 ') if delayed else ('【金融快訊】 ' if stream == 'finance' else '【重大快訊】 ')
            # 分類前綴只用來決定顏色與 WV 表情，送出前由 notification_format 拿掉（2026-11-29 本人選「新聞卡精簡」）。
            card['title'] = prefix + card['title']
            if not record_preflight(state,[row],card,now):
                retained.append(row)
                continue
            news.send_discord(destinations[stream], card, '金融風向' if stream == 'finance' else '幣圈有事',source_items=[row],observed_at=now)
            delivered([row]); immediate_count += 1; sent += 1
            state['pending'] = [news.serialize_pending(r) for r in ready if r['id'] not in seen]
            news.save_state(state)
        else:
            retained.append(row)
    state['pending'] = [news.serialize_pending(r) for r in retained if r['id'] not in seen]
    local = now.astimezone(news.TAIPEI)
    if local.hour >= 20:
        slot = f'daily:{local:%Y-%m-%d}'
        slots = state.setdefault('stream_digest_progress', {})
        # Keep any existing same-day crypto quota on migration.
        if 'crypto' not in slots and (state.get('digest_progress') or {}).get('slot') == slot:
            slots['crypto'] = dict(state['digest_progress'])
        for stream in ('crypto', 'finance'):
            progress = slots.setdefault(stream, {'slot': slot, 'ids': [], 'closed': False})
            if progress['slot'] != slot:
                progress = {'slot': slot, 'ids': [], 'closed': False}; slots[stream] = progress
            if stream == 'crypto' and state.get('last_digest_slot') == slot:
                progress['closed'] = True
            if progress['closed']:
                continue
            pool = [r for r in retained if r['id'] not in seen and stream_for(r) == stream]
            # 2026-12-06 本人選「照建議改」：全球錢線依重要性排、同一主角一天一格；幣圈同一件事合成一格。
            pool = finance_digest_rows(pool, history, now) if stream == 'finance' else crypto_digest_rows(pool)
            selected = pool[:max(0, 5-len(progress['ids']))]
            for group in slim_policy.digest_groups(selected, now):
                card = slim_policy.digest_card(group, now)
                # 2026-11-29 本人選「新聞卡精簡」：標題加星期；全球錢線每天同一句的閱讀提示拿掉。
                card['title'] = ('【金融新聞】 🌐 全球錢線' if stream == 'finance' else '【加密新聞】 🪙 幣圈有事') + f'｜{local:%m/%d}（{"一二三四五六日"[local.weekday()]}）'
                if not record_preflight(state,group,card,now):
                    continue
                news.send_discord(destinations[stream], card, '金融風向' if stream == 'finance' else '幣圈有事',source_items=group,observed_at=now)
                delivered(group)
                progress['ids'].extend(r['id'] for r in group)
                state['pending'] = [news.serialize_pending(r) for r in retained if r['id'] not in seen]
                news.save_state(state); sent += 1
            if selected and all(r['id'] in seen for r in selected):
                progress['closed'] = True
                news.save_state(state)
    cutoff = (now - timedelta(days=14)).date().isoformat()
    state['seen'] = {k: d for k, d in seen.items() if d >= cutoff}
    translation_cutoff = (now-timedelta(days=30)).date().isoformat()
    state['translation_cache'] = {k: v for k, v in state.get('translation_cache', {}).items() if v.get('date', '') >= translation_cutoff}
    news.save_state(state)
    return len(all_rows), sent
