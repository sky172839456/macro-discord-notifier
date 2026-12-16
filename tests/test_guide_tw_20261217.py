import copy
import hashlib
import unittest
from unittest import mock

import guide_tw_20261217 as g

GUILD = '1524947809499877486'
MACRO_GUIDE = ('# 🏦｜數據有話說\n\n### 01｜這裡看什麼？\n📅 **每日時間表**｜當日。\n'
               '🏛️ **政策談話**｜已核對的聯準會主席重要政策資訊。\n\n### 02｜什麼時候更新？\n07:00後')
FINANCE_GUIDE = ('# 🌐｜全球錢線\n\n### 01｜這裡看什麼？\n🏛️ **政策與利率**｜可能影響加密市場的政策、利率與資金事件。\n'
                 '🏦 **銀行與機構**｜重要資金動態與金融風險。\n🏢 **企業與產業**｜科技、能源等具市場關聯的實質進展。')
ASSET = b'avatar'
CHANNELS = {'DISCORD_WEBHOOK_URL': '1524973145780654091', 'DISCORD_FINANCE_NEWS_WEBHOOK_URL': '1560822835826532432',
            'DISCORD_TW_CLOSE_WEBHOOK_URL': '1590000000000000001'}


class FakeDiscord:
    def __init__(self):
        self.hooks = {f'https://discord.com/api/webhooks/{i}/t': (secret, str(700 + i)) for i, secret in enumerate(CHANNELS)}
        self.messages = {
            '1560879858110824489': dict(id='1560879858110824489', channel_id=CHANNELS['DISCORD_WEBHOOK_URL'], webhook_id='700', pinned=True, content=MACRO_GUIDE),
            '1560879859604004926': dict(id='1560879859604004926', channel_id=CHANNELS['DISCORD_FINANCE_NEWS_WEBHOOK_URL'], webhook_id='701', pinned=True, content=FINANCE_GUIDE),
        }
        self.edits, self.posts, self.branded = [], [], []

    def env(self, **extra):
        env = {secret: url for url, (secret, _) in self.hooks.items()}
        env.update(extra)
        return env

    def call(self, url, changes=None):
        if '/messages/' in url:
            msg = self.messages[url.rsplit('/', 1)[1]]
            if changes is not None:
                self.edits.append(msg['id']); msg['content'] = changes['content']
            return copy.deepcopy(msg)
        secret, hook_id = self.hooks[url]
        if changes is not None:
            self.branded.append(changes['name'])
            return dict(name=changes['name'], avatar='hash')
        return dict(id=hook_id, guild_id=GUILD, channel_id=CHANNELS[secret], type=1)

    def send(self, url, payload):
        self.posts.append(payload)
        msg = dict(id='1590000000000000099', channel_id=CHANNELS['DISCORD_TW_CLOSE_WEBHOOK_URL'], content=payload['content'], pinned=False)
        self.messages[msg['id']] = msg
        return msg


class GuideTwTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(g.EXPECTED, CHANNELS)
        patcher.start(); self.addCleanup(patcher.stop)
        sha = mock.patch.object(g, 'ASSET_SHA', hashlib.sha256(ASSET).hexdigest())
        sha.start(); self.addCleanup(sha.stop)
        self.d = FakeDiscord()

    def run_g(self, **extra):
        return g.run(self.d.env(**extra), call=self.d.call, send=self.d.send, asset=ASSET)

    def test_dry_run_changes_nothing(self):
        result = self.run_g()
        self.assertFalse(result['applied'])
        self.assertEqual((self.d.edits, self.d.posts, self.d.branded), ([], [], []))
        self.assertTrue(all(m.get('changed', True) for m in result['messages'][:2]))

    def test_apply_edits_only_the_approved_lines_and_posts_one_guide(self):
        plan = self.run_g()['plan_hash']
        result = self.run_g(APPLY_GUIDE_TW='true', EXPECTED_GUIDE_PLAN_HASH=plan)
        macro = self.d.messages['1560879858110824489']['content']
        finance = self.d.messages['1560879859604004926']['content']
        self.assertIn('🇹🇼 **台股行事曆**｜台股休市、台指期結算、央行理監事會、台積電法說會', macro)
        self.assertTrue(macro.startswith(MACRO_GUIDE.split('🏛️')[0]))
        self.assertIn('聯準會與各國央行、利率與資金事件', finance)
        self.assertIn('美股企業、科技、能源等實質進展', finance)
        self.assertIn('🏦 **銀行與機構**｜重要資金動態與金融風險。', finance)
        self.assertNotIn('可能影響加密市場', finance)
        self.assertEqual(len(self.d.posts), 1)
        self.assertEqual(self.d.branded, ['WV｜台美股收盤'])
        self.assertEqual(result['new_message_id'], '1590000000000000099')
        self.assertIn('# 🧾｜收盤對帳單', self.d.posts[0]['content'])
        self.assertIn(g.LINE, self.d.posts[0]['content'])
        self.assertEqual(self.d.posts[0]['allowed_mentions'], {'parse': []})

    def test_rerun_with_posted_id_does_not_post_again(self):
        plan = self.run_g()['plan_hash']
        first = self.run_g(APPLY_GUIDE_TW='true', EXPECTED_GUIDE_PLAN_HASH=plan)
        again = self.run_g(CLOSE_GUIDE_MESSAGE_ID=first['new_message_id'])
        self.run_g(APPLY_GUIDE_TW='true', EXPECTED_GUIDE_PLAN_HASH=again['plan_hash'], CLOSE_GUIDE_MESSAGE_ID=first['new_message_id'])
        self.assertEqual(len(self.d.posts), 1)
        self.assertEqual(len(self.d.edits), 2)

    def test_wrong_plan_hash_refuses(self):
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            self.run_g(APPLY_GUIDE_TW='true', EXPECTED_GUIDE_PLAN_HASH='x')
        self.assertEqual(self.d.posts, [])

    def test_guide_edited_by_someone_else_refuses(self):
        self.d.messages['1560879859604004926']['content'] = '# 🌐｜全球錢線\n別人改過'
        with self.assertRaisesRegex(ValueError, 'not found'):
            self.run_g()

    def test_close_guide_fits_and_names_sources(self):
        self.assertLess(len(g.CLOSE_GUIDE), 2000)
        self.assertIn('政府資料開放授權條款第1版', g.CLOSE_GUIDE)
        self.assertNotIn('三大法人', g.CLOSE_GUIDE)


if __name__ == '__main__':
    unittest.main()
