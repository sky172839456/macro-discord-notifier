"""DC 台美股重拆（2026-12-17 本人核准確認包）的一次性指南工作。

1. 🏦 數據有話說、🌐 全球錢線：原地編輯既有釘選指南（只換確認包第 4.5 節那幾行），不發新訊息。
2. 🧾 收盤對帳單：新 Webhook 套上 WV 頭像與名稱，再發一則新指南（發完由本人釘選；Webhook 不能釘選）。

不帶 APPLY_GUIDE_TW=true 時只列計畫與雜湊；套用時要帶同一個 plan_hash，改前會再讀一次確認沒被別人改過。
不印 Webhook 網址；輸出只有頻道 ID、訊息 ID 與雜湊。
"""
import base64, hashlib, json, os
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from guide_layout import LINE, digest, layout
from routing_audit import EXPECTED
from sender_identity import sender_name
from webhook_branding import ASSET_SHA, api, validate

MACRO = ('DISCORD_WEBHOOK_URL', '1560879858110824489')
FINANCE = ('DISCORD_FINANCE_NEWS_WEBHOOK_URL', '1560879859604004926')
CLOSE_SECRET = 'DISCORD_TW_CLOSE_WEBHOOK_URL'

EDITS = {
    MACRO: [(
        '🏛️ **政策談話**｜已核對的聯準會主席重要政策資訊。',
        '🏛️ **政策談話**｜已核對的聯準會主席重要政策資訊。\n'
        '🇹🇼 **台股行事曆**｜台股休市、台指期結算、央行理監事會、台積電法說會（後兩項依官方公告手動更新）。',
    )],
    FINANCE: [
        ('🏛️ **政策與利率**｜可能影響加密市場的政策、利率與資金事件。',
         '🏛️ **政策與利率**｜聯準會與各國央行、利率與資金事件。'),
        ('🏢 **企業與產業**｜科技、能源等具市場關聯的實質進展。',
         '🏢 **企業與產業**｜美股企業、科技、能源等實質進展。'),
    ],
}

CLOSE_GUIDE = layout('\n\n'.join([
    '# 🧾｜收盤對帳單\n-# 頻道指南・昨天收在哪，早上對一次帳。',
    '### 01｜這裡看什麼？\n📈 **台股**｜加權指數收盤、漲跌、成交金額。\n🇺🇸 **美國**｜10 年期公債殖利率，以及跟前一交易日的差。',
    '### 02｜什麼時候更新？\n**台股交易日早上**一則（07:00後）。證交所兩份資料日期一致才發，台股休市不發；美國休市就寫上一個交易日的日期。',
    '### 03｜怎麼讀？\n只列數字和資料日期，不推論原因。美股指數點位有授權限制，這裡不放；美股消息看 <#1560822835826532432>，美國數據看 <#1524973145780654091>。',
    '### 🛎️ 有錯誤或操作問題？\n到 <#1559218041634689095> 點「**私人回報**」，附上原訊息連結與問題說明。',
    '-# 資料：臺灣證券交易所 OpenAPI（政府資料開放授權條款第1版）、美國財政部｜台灣時間｜不構成投資建議。',
]))


def edited(content, pairs):
    for old, new in pairs:
        if content.count(old) != 1:
            raise ValueError('guide line not found exactly once')
        content = content.replace(old, new)
    return content


def post(webhook, payload):
    parsed = urlparse(webhook)
    if parsed.scheme != 'https' or parsed.hostname not in ('discord.com', 'discordapp.com') or not parsed.path.startswith('/api/webhooks/') or parsed.query:
        raise ValueError('unapproved webhook URL')
    request = Request(webhook + '?wait=true', data=json.dumps(payload).encode(), method='POST',
                      headers={'Content-Type': 'application/json', 'User-Agent': 'WV-guide-tw/1.0'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def run(environ=None, call=api, send=post, asset=None):
    env = os.environ if environ is None else environ
    plans = []
    for (secret, message_id), pairs in EDITS.items():
        webhook = env.get(secret)
        if not webhook:
            raise ValueError('guide connection missing')
        meta = call(webhook)
        validate(meta, EXPECTED[secret])
        route = webhook + '/messages/' + message_id
        before = call(route)
        if (str(before.get('id')) != message_id or str(before.get('channel_id')) != EXPECTED[secret]
                or str(before.get('webhook_id')) != str(meta['id']) or not before.get('pinned')
                or before.get('embeds') or before.get('components') or not before.get('content')):
            raise ValueError('guide identity mismatch')
        new_lines = [new for _, new in pairs]
        if all(n in before['content'] for n in new_lines):
            content = before['content']  # 已套用過
        else:
            content = edited(before['content'], pairs)
        if len(content) > 2000:
            raise ValueError('guide length exceeded')
        plans.append(dict(route=route, content=content, before=before,
                          summary=dict(message_id=message_id, channel_id=EXPECTED[secret],
                                       before_hash=digest(before['content']), after_hash=digest(content),
                                       changed=content != before['content'])))
    close_hook = env.get(CLOSE_SECRET)
    if not close_hook:
        raise ValueError('close webhook missing')
    close_meta = call(close_hook)
    validate(close_meta, EXPECTED[CLOSE_SECRET])
    if len(CLOSE_GUIDE) > 2000:
        raise ValueError('close guide length exceeded')
    posted_id = env.get('CLOSE_GUIDE_MESSAGE_ID', '')
    summaries = [p['summary'] for p in plans] + [dict(channel_id=EXPECTED[CLOSE_SECRET], new_guide_hash=digest(CLOSE_GUIDE),
                                                      already_posted=posted_id or None)]
    plan_hash = digest(json.dumps(summaries, sort_keys=True))
    apply = env.get('APPLY_GUIDE_TW') == 'true'
    result = dict(applied=apply, plan_hash=plan_hash, messages=summaries, new_message_id=None)
    if not apply:
        return result
    if env.get('EXPECTED_GUIDE_PLAN_HASH') != plan_hash:
        raise ValueError('guide plan changed')
    for p in plans:
        current = call(p['route'])
        if current['content'] != p['before']['content'] or not current.get('pinned'):
            raise ValueError('guide changed before apply')
    for p in plans:
        if p['content'] != p['before']['content']:
            call(p['route'], {'content': p['content'], 'allowed_mentions': {'parse': []}})
        after = call(p['route'])
        if after.get('content') != p['content'] or not after.get('pinned') or after.get('webhook_id') != p['before']['webhook_id']:
            raise ValueError('guide readback mismatch')
    if posted_id:
        current = call(close_hook + '/messages/' + posted_id)
        if current.get('content') != CLOSE_GUIDE:
            raise ValueError('posted close guide differs')
        result['new_message_id'] = posted_id
        return result
    image = asset if asset is not None else Path(__file__).with_name('assets').joinpath('wv-information-avatar.png').read_bytes()
    if hashlib.sha256(image).hexdigest() != ASSET_SHA:
        raise ValueError('avatar asset changed')
    name = sender_name('tw_close')
    branded = call(close_hook, {'name': name, 'avatar': 'data:image/png;base64,' + base64.b64encode(image).decode()})
    if branded.get('name') != name or not branded.get('avatar'):
        raise ValueError('close webhook branding failed')
    sent = send(close_hook, {'content': CLOSE_GUIDE, 'username': name, 'allowed_mentions': {'parse': []}})
    if str(sent.get('channel_id')) != EXPECTED[CLOSE_SECRET] or sent.get('content') != CLOSE_GUIDE:
        raise ValueError('close guide readback mismatch')
    result['new_message_id'] = str(sent['id'])
    return result


if __name__ == '__main__':
    try:
        print(json.dumps(run(), ensure_ascii=False))
    except Exception as e:
        print(json.dumps(dict(failed=True, error_type=type(e).__name__, http_status=getattr(e, 'code', None))))
        raise SystemExit(1)
