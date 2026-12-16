import copy
import unittest
from unittest import mock

import guide_fix_20261217 as g

GUILD = '1524947809499877486'
MARKET = '1526037827115028622'
FINANCE = '1560822835826532432'
MARKET_GUIDE = ('# ☕｜行情醒腦室\n-# 頻道指南・看懂市場狀態，別把摘要當進出場指令。\n\n──────────────\n\n'
                '### 01｜這裡看什麼？\n分區整理價格。')
FINANCE_GUIDE = ('# 🌐｜全球錢線\n\n### 03｜怎麼讀？\n'
                 '先看**發生什麼**，再看**可能影響哪個環節**，需要細節就點原文。\n'
                 '可能關聯是觀察，不代表價格一定上漲或下跌。核心總經數據請看 <#1524973145780654091>。\n\n'
                 '### 🛎️ 有錯誤或操作問題？')
# ☕ 四個 Secret 都指向同一頻道；只有每週那支是發指南的 Webhook（測試故意不放第一個）。
HOOKS = {
    'DISCORD_DAILY_SUMMARY_WEBHOOK_URL': ('https://discord.com/api/webhooks/1/a', '111', MARKET),
    'DISCORD_WEEKLY_SUMMARY_WEBHOOK_URL': ('https://discord.com/api/webhooks/2/b', '1526042461225484428', MARKET),
    'DISCORD_MACRO_ANALYSIS_WEBHOOK_URL': ('https://discord.com/api/webhooks/3/c', '333', MARKET),
    'DISCORD_TECHNICAL_ANALYSIS_WEBHOOK_URL': ('https://discord.com/api/webhooks/4/d', '444', MARKET),
    'DISCORD_FINANCE_NEWS_WEBHOOK_URL': ('https://discord.com/api/webhooks/5/e', '1560828938790371409', FINANCE),
}


class FakeDiscord:
    def __init__(self):
        self.by_url = {url: (secret, hook_id, channel) for secret, (url, hook_id, channel) in HOOKS.items()}
        self.messages = {
            '1560879861248036926': dict(id='1560879861248036926', channel_id=MARKET, webhook_id='1526042461225484428',
                                        pinned=True, content=MARKET_GUIDE),
            '1560879859604004926': dict(id='1560879859604004926', channel_id=FINANCE, webhook_id='1560828938790371409',
                                        pinned=True, content=FINANCE_GUIDE),
        }
        self.edits = []

    def env(self, **extra):
        env = {secret: url for secret, (url, _, _) in HOOKS.items()}
        env.update(extra)
        return env

    def call(self, url, changes=None):
        if '/messages/' in url:
            hook = url.split('/messages/')[0]
            msg = self.messages[url.rsplit('/', 1)[1]]
            if self.by_url[hook][1] != msg['webhook_id']:
                raise AssertionError('wrong webhook used')
            if changes is not None:
                self.edits.append(msg['id'])
                msg['content'] = changes['content']
            return copy.deepcopy(msg)
        secret, hook_id, channel = self.by_url[url]
        return dict(id=hook_id, guild_id=GUILD, channel_id=channel, type=1)


class GuideFixTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(g.EXPECTED, {s: c for s, (_, _, c) in HOOKS.items()})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.d = FakeDiscord()

    def run_g(self, **extra):
        return g.run(self.d.env(**extra), call=self.d.call)

    def test_dry_run_changes_nothing(self):
        result = self.run_g()
        self.assertFalse(result['applied'])
        self.assertEqual(self.d.edits, [])
        self.assertTrue(all(m['changed'] for m in result['messages']))

    def test_apply_changes_only_title_and_finance_03(self):
        plan = self.run_g()['plan_hash']
        self.run_g(APPLY_GUIDE_FIX='true', EXPECTED_GUIDE_PLAN_HASH=plan)
        market = self.d.messages['1560879861248036926']['content']
        finance = self.d.messages['1560879859604004926']['content']
        self.assertTrue(market.startswith('# ☕｜幣圈醒腦室\n-# 頻道指南'))
        self.assertNotIn('行情醒腦室', market)
        self.assertEqual(market.split('\n', 1)[1], MARKET_GUIDE.split('\n', 1)[1])
        self.assertIn('先看**發生什麼**、**牽動誰**，需要細節就點原文。\n核心總經數據請看 <#1524973145780654091>。', finance)
        self.assertNotIn('可能影響哪個環節', finance)
        self.assertNotIn('可能關聯', finance)
        self.assertTrue(finance.endswith('### 🛎️ 有錯誤或操作問題？'))

    def test_rerun_after_apply_is_noop(self):
        plan = self.run_g()['plan_hash']
        self.run_g(APPLY_GUIDE_FIX='true', EXPECTED_GUIDE_PLAN_HASH=plan)
        again = self.run_g()
        self.assertFalse(any(m['changed'] for m in again['messages']))
        self.run_g(APPLY_GUIDE_FIX='true', EXPECTED_GUIDE_PLAN_HASH=again['plan_hash'])
        self.assertEqual(len(self.d.edits), 2)

    def test_wrong_plan_hash_refuses(self):
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            self.run_g(APPLY_GUIDE_FIX='true', EXPECTED_GUIDE_PLAN_HASH='x')
        self.assertEqual(self.d.edits, [])

    def test_missing_guide_webhook_refuses(self):
        env = self.d.env()
        del env['DISCORD_WEEKLY_SUMMARY_WEBHOOK_URL']
        with self.assertRaisesRegex(ValueError, 'webhook not found'):
            g.run(env, call=self.d.call)

    def test_guide_edited_by_someone_else_refuses(self):
        self.d.messages['1560879859604004926']['content'] = '# 🌐｜全球錢線\n別人改過'
        with self.assertRaisesRegex(ValueError, 'not found'):
            self.run_g()


if __name__ == '__main__':
    unittest.main()
