"""12-17 總整理後本人選「DC 頻道小字一次改」的一次性導覽工作（只原地改兩則既有釘選指南，不發新訊息）。

1. ☕ 幣圈醒腦室：指南標題「# ☕｜行情醒腦室」改成頻道現名「# ☕｜幣圈醒腦室」。
2. 🌐 全球錢線：指南 03 拿掉「可能影響哪個環節」「可能關聯是觀察」這組加密關聯讀法。

☕ 有四個 Secret 都指向同一頻道；用訊息原本的 Webhook ID 找出發這則指南的那一個。
不帶 APPLY_GUIDE_FIX=true 時只列計畫與雜湊；套用時要帶同一個 plan_hash。不印 Webhook 網址。
"""
import json, os

from guide_layout import digest
from guide_tw_20261217 import edited
from routing_audit import EXPECTED
from webhook_branding import api, validate

MARKET_SECRETS = ('DISCORD_DAILY_SUMMARY_WEBHOOK_URL', 'DISCORD_WEEKLY_SUMMARY_WEBHOOK_URL',
                  'DISCORD_MACRO_ANALYSIS_WEBHOOK_URL', 'DISCORD_TECHNICAL_ANALYSIS_WEBHOOK_URL')
TARGETS = (
    # (可用的 Secret, 訊息 ID, 發這則指南的 Webhook ID, 要換的句子)
    (MARKET_SECRETS, '1560879861248036926', '1526042461225484428', [
        ('# ☕｜行情醒腦室\n', '# ☕｜幣圈醒腦室\n'),
    ]),
    (('DISCORD_FINANCE_NEWS_WEBHOOK_URL',), '1560879859604004926', '1560828938790371409', [
        ('先看**發生什麼**，再看**可能影響哪個環節**，需要細節就點原文。\n可能關聯是觀察，不代表價格一定上漲或下跌。',
         '先看**發生什麼**、**牽動誰**，需要細節就點原文。\n'),
    ]),
)


def pick(env, secrets, webhook_id, call):
    for secret in secrets:
        webhook = env.get(secret)
        if not webhook:
            continue
        meta = call(webhook)
        validate(meta, EXPECTED[secret])
        if str(meta['id']) == webhook_id:
            return secret, webhook, meta
    raise ValueError('guide webhook not found')


def run(environ=None, call=api):
    env = os.environ if environ is None else environ
    plans = []
    for secrets, message_id, webhook_id, pairs in TARGETS:
        secret, webhook, meta = pick(env, secrets, webhook_id, call)
        route = webhook + '/messages/' + message_id
        before = call(route)
        if (str(before.get('id')) != message_id or str(before.get('channel_id')) != EXPECTED[secret]
                or str(before.get('webhook_id')) != str(meta['id']) or not before.get('pinned')
                or before.get('embeds') or before.get('components') or not before.get('content')):
            raise ValueError('guide identity mismatch')
        if all(new in before['content'] for _, new in pairs) and not any(old in before['content'] for old, _ in pairs):
            content = before['content']  # 已套用過
        else:
            content = edited(before['content'], pairs)
        if len(content) > 2000:
            raise ValueError('guide length exceeded')
        plans.append(dict(route=route, content=content, before=before,
                          summary=dict(message_id=message_id, channel_id=EXPECTED[secret],
                                       before_hash=digest(before['content']), after_hash=digest(content),
                                       changed=content != before['content'])))
    summaries = [p['summary'] for p in plans]
    plan_hash = digest(json.dumps(summaries, sort_keys=True))
    apply = env.get('APPLY_GUIDE_FIX') == 'true'
    result = dict(applied=apply, plan_hash=plan_hash, messages=summaries)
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
    return result


if __name__ == '__main__':
    try:
        print(json.dumps(run(), ensure_ascii=False))
    except Exception as e:
        print(json.dumps(dict(failed=True, error_type=type(e).__name__, http_status=getattr(e, 'code', None))))
        raise SystemExit(1)
