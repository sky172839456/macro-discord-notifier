"""One member slot per article URL, across both news channels.

2026-11-26 全球錢線每日整理 04、05 是同一篇 CNBC（來源改標題後各抓一次）。
同一篇＝正規化後網址相同（大小寫、www／AMP 版本、追蹤參數、#、結尾斜線）。
同一輪只留最新版本，舊版本的 ID 併入新版並記為已處理，不另占名額；
已送出過的網址不再占每日整理名額。唯一例外是既有的「來源更新」重大快訊：
同網址內容有重大變動、而且新版本本身就是重大快訊時，照原本規則標示「來源更新」。
跨頻道也一樣：同一網址在加密與金融合計只占一格，頻道由最新版本的標題決定。
不同網址的同主題報導不在這裡處理（交給 same_news_event）。名額空出來也不另外補件。
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query keys that only describe how a reader arrived, never which article it is.
TRACKING_KEYS = re.compile(
    r'^(?:utm_[a-z0-9_]*|fbclid|gclid|dclid|gbraid|wbraid|msclkid|yclid|mc_cid|mc_eid|igshid|_ga|_gl|'
    r'cmpid|ref|ref_src|src|__source|mod|taid|ncid|sr_share|smid|guccounter|guce_referr?er\w*|'
    r'at_medium|at_campaign|outputtype|amp|amp_js_v|usqp)$', re.I)


def article_key(url):
    """Normalized article URL; '' when there is no usable URL (never grouped)."""
    raw = str(url or '').strip()
    if not raw:
        return ''
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or '').lower()
        port = parts.port
    except ValueError:
        return ''
    if not host:
        return ''
    for prefix in ('www.', 'amp.'):
        if host.startswith(prefix):
            host = host[len(prefix):]
    path = parts.path or ''
    path = re.sub(r'/amp/?$', '', path, flags=re.I)          # /story/amp
    path = re.sub(r'^/amp(?=/)', '', path, flags=re.I)        # /amp/story
    path = re.sub(r'\.amp(?=\.html?$)', '', path, flags=re.I)  # story.amp.html
    path = path.rstrip('/')
    query = sorted((key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                   if not TRACKING_KEYS.match(key))
    scheme = (parts.scheme or 'https').lower()
    scheme = 'https' if scheme == 'http' else scheme
    netloc = host + (f':{port}' if port and port not in (80, 443) else '')
    return urlunsplit((scheme, netloc, path, urlencode(query), ''))


def one_version_per_article(rows, seen=None, day=None):
    """Keep only the newest version of each article URL, in the original order.

    Older versions are folded into the kept row (``merged_ids``) and, when
    ``seen`` is given, recorded there so a stale cache/retry copy cannot return.
    Equal publication times keep the earlier row (fresh fetches come first).
    """
    from notification_quality import published_time
    from news_editorial import member_ids
    groups = {}
    for index, row in enumerate(rows):
        key = article_key(row.get('url'))
        if key:
            groups.setdefault(key, []).append(index)
    newest = {key: max(indexes, key=lambda i: (published_time(rows[i]['published']), -i))
              for key, indexes in groups.items()}
    kept = []
    for index, row in enumerate(rows):
        key = article_key(row.get('url'))
        if not key or len(groups[key]) == 1:
            kept.append(row)
            continue
        if newest[key] != index:
            continue
        older = [rows[i] for i in groups[key] if i != index]
        merged = dict(row)
        merged['merged_ids'] = [i for i in dict.fromkeys(
            member_ids(row) + [identifier for old in older for identifier in member_ids(old)]) if i != row['id']]
        refs, urls = [], {key}
        for ref in [*row.get('related_sources', []), *[r for old in older for r in old.get('related_sources', [])]]:
            ref_key = article_key(ref.get('url'))
            if ref_key and ref_key not in urls:
                refs.append(ref)
                urls.add(ref_key)
        if refs or 'related_sources' in row:
            merged['related_sources'] = refs
        if seen is not None:
            # The newer version replaces these copies; it alone may still be delivered.
            for identifier in merged['merged_ids']:
                if identifier not in member_ids(row):
                    seen[identifier] = day
        kept.append(merged)
    return kept


def delivered_article(row, history):
    key = article_key(row.get('url'))
    return bool(key) and any(article_key(h.get('url')) == key for h in history)


def urgent(row):
    """Same admission as news_streams.run: finance titles also need the policy/service rule."""
    import slim_policy
    import news_auto_recovery as auto
    from news_streams import stream_for
    return bool(slim_policy.material_news(row) and (stream_for(row) == 'crypto' or auto.material_news(row)))


def repeat_article(row, history):
    """An already-delivered URL never takes another slot, except the labelled urgent source update.

    Only a materially changed copy reaches this point (an unchanged one already
    matched same_news_event); if it is itself urgent it keeps the 來源更新 path.
    """
    return delivered_article(row, history) and not urgent(row)
