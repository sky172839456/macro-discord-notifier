"""2026-11-27 幣圈有事：幣安駭案四週後提款全面恢復，被三家媒體各推一張重大快訊。

06:34 Cointelegraph、13:39 CoinDesk、22:19 Decrypt（台灣時間）都在報同一份幣安公告；
措辭不同、金額寫 6.3B／6.4B，舊的相似度比對沒認出來。同一主體＋「提款全面恢復」里程碑
36 小時內只發第一則，後到的併入來源或略過。分批／部分幣種、計畫、再次暫停、別家交易所、
不同金額的別起駭案、監管與其他後續新聞（英國 FCA、Tether 歸還凍結資金）都不合併。
標題為真實報導；摘要為依原文意思改寫的測試文字。測試不連網、不送 Discord。
"""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import content_contract
import crypto_news_notifier as news
import news_editorial as editorial
import news_streams as streams


def at(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


COINTELEGRAPH = ('Binance completes withdrawal recovery four weeks after $6.3B hack',
                 'The exchange said all withdrawals suspended after the October hack are now available again.',
                 'https://cointelegraph.com/news/binance-completes-withdrawal-recovery-four-weeks-after-63b-hack',
                 'Cointelegraph', at('2026-11-26T21:33:47+00:00'),
                 '幣安在63億美元駭客攻擊四週後完成提款恢復', '該交易所表示，十月駭客事件後暫停的所有提款現已恢復。')
COINDESK = ('Binance says its withdrawal suspension is over four weeks after a $6.3 billion hack',
            'Binance said it has lifted the withdrawal suspensions imposed after the October hack.',
            'https://www.coindesk.com/markets/2026/11/27/binance-says-its-withdrawal-suspension-is-over-four-weeks-after-a-usd6-3-billion-hack',
            'CoinDesk', at('2026-11-27T04:45:47+00:00'),
            '幣安表示，63億美元駭客攻擊四週後，其提款暫停已結束', '幣安表示，已解除十月駭客事件後實施的提款暫停。')
DECRYPT = ('Binance Fully Lifts Withdrawal Suspension Four Weeks After $6.4B Hack',
           'Binance has restored all withdrawals following the October hack.',
           'https://decrypt.co/384121/binance-fully-lifts-withdrawal-suspension-four-weeks-after-6-4b-hack',
           'Decrypt', at('2026-11-27T13:24:17+00:00'),
           '幣安在64億美元駭客攻擊四週後全面解除提款暫停', '幣安已在十月駭客事件後恢復所有提款。')
# CoinDesk 之後把同一網址的標題改成這句。
COINDESK_EDIT = 'Binance says customer withdrawals are fully restored, four weeks after the $6.3 billion hack'

DIFFERENT_EVENTS = (
    # 監管引用駭案：新的監管進展，不是提款里程碑
    ('UK Regulator Cites Binance Hack as It Plans Tougher DeFi Rules Than US and EU: Report',
     'The FCA plans to require DeFi platforms to be authorized and to keep regulated exchanges from routing UK retail trades to them.'),
    ('UK regulator plans tighter DeFi rules, citing $6.3B Binance hack: Report',
     'North Korea-linked hackers used DeFi protocols to launder the stolen Binance funds.'),
    # 別的主體、別的動作
    ('Tether returns $1.28B frozen USDT', 'Tether says it has returned frozen USDT to victims of hacks and scams.'),
    # 第一階段只開放部分幣種（11/01 真實標題）
    ('Binance opens crypto withdrawals in phases starting with bitcoin following $6.3 billion hack',
     'Binance reopens customer withdrawals following a record $6.3 billion exploit. Bitcoin leads the first phase.'),
    ('Binance resumes Bitcoin withdrawals after $6.3B hack', 'Bitcoin withdrawals are available again.'),
    # 計畫、尚未、再次暫停
    ('Binance plans to restore all withdrawals next week after $6.3B hack', 'The exchange gave a target date.'),
    ('Binance says withdrawals will resume soon after $6.3B hack', 'No date was given.'),
    ('Binance halts withdrawals again days after restoring them', 'A new incident is under review.'),
    # 別家交易所、別起駭案
    ('Bybit fully restores withdrawals after $6.3B hack scare', 'Bybit says all withdrawals work again.'),
    ('Binance restores all withdrawals after $49 million exploit', 'A different incident.'),
)


def row(title, summary, url, source, published, key=None):
    return {'id': key or source, 'title': title, 'summary': summary, 'url': url, 'source': source,
            'official': False, 'published': published}


def report(spec, key=None):
    title, summary, url, source, published, title_zh, summary_zh = spec
    item = row(title, summary, url, source, published, key)
    item.update(title_zh=title_zh, summary_zh_points=[summary_zh], auto_copy_version=2, summary_basis='rss',
                summary_check_source=summary, category=news.category_for(title + ' ' + summary))
    return content_contract.stamp(item, [{'source': summary, 'zh': summary_zh}])


class WithdrawalMilestoneTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1', 'NEWS_SPLIT_STREAMS': '1',
                                      'CONTENT_PREFLIGHT_STRICT': '1', 'MATERIAL_INBOX_ENABLED': '0',
                                      'DISCORD_CRYPTO_NEWS_WEBHOOK_URL': 'https://crypto.invalid',
                                      'DISCORD_FINANCE_NEWS_WEBHOOK_URL': 'https://finance.invalid',
                                      'DISCORD_LOG_WEBHOOK_URL': ''})
        env.start(); self.addCleanup(env.stop)
        offline = patch.object(news, 'translate_text', side_effect=ValueError('tests never call a translator'))
        offline.start(); self.addCleanup(offline.stop)
        self.reports = [report(spec) for spec in (COINTELEGRAPH, COINDESK, DECRYPT)]

    def test_three_outlets_and_the_headline_edit_are_one_milestone(self):
        edited = dict(self.reports[1], id='CoinDesk-edit', title=COINDESK_EDIT)
        rows = self.reports + [edited]
        for i, left in enumerate(rows):
            self.assertEqual(editorial.withdrawal_milestone(left), ('withdrawals_restored', 'binance'), left['title'])
            for right in rows[i + 1:]:
                with self.subTest(left=left['title'], right=right['title']):
                    self.assertTrue(news.same_news_event(left, right))
                    self.assertTrue(news.same_news_event(right, left))
        merged = news.deduplicate([dict(r) for r in self.reports])
        self.assertEqual(len(merged), 1)
        self.assertEqual(set([merged[0]['id'], *merged[0]['merged_ids']]), {'Cointelegraph', 'CoinDesk', 'Decrypt'})
        self.assertEqual(len(merged[0]['related_sources']), 2)

    def test_first_report_is_still_urgent(self):
        for item in self.reports:
            self.assertTrue(editorial.safety_candidate(item), item['title'])
            self.assertTrue(news.slim_policy.material_news(item), item['title'])

    def test_different_events_are_not_merged(self):
        for title, summary in DIFFERENT_EVENTS:
            other = row(title, summary, 'https://example.invalid/other', 'Other', self.reports[2]['published'])
            for item in self.reports:
                with self.subTest(other=title, report=item['source']):
                    self.assertFalse(editorial.same_service_milestone(item, other))
                    self.assertFalse(news.same_news_event(item, other))
                    self.assertFalse(news.same_news_event(other, item))

    def test_window_is_36_hours(self):
        first = self.reports[0]
        inside = dict(self.reports[2], published=first['published'] + timedelta(hours=35))
        outside = dict(self.reports[2], published=first['published'] + timedelta(hours=37))
        self.assertTrue(editorial.same_service_milestone(first, inside))
        self.assertFalse(editorial.same_service_milestone(first, outside))
        self.assertFalse(news.same_news_event(first, outside))

    def run_at(self, now, rows, state):
        with patch.object(news, 'load_state', return_value=state), patch.object(news, 'save_state'), \
             patch.object(news, 'fetch_all', return_value=(rows, [('mock', len(rows), None)])), \
             patch.object(streams, 'fetch_finance', return_value=([], [('finance', 0, None)])), \
             patch.object(news, 'send_discord') as send:
            news.run(now)
        return send

    def test_production_runs_send_only_the_first_report(self):
        state = {'initialized': True, 'finance_initialized': True, 'seen': {}, 'pending': []}
        first = self.run_at(at('2026-11-26T22:34:00+00:00'), [self.reports[0]], state)  # 台灣 11/27（五）06:34
        self.assertEqual(first.call_count, 1)
        self.assertEqual(first.call_args.args[0], 'https://crypto.invalid')
        self.assertEqual([r['id'] for r in first.call_args.kwargs['source_items']], ['Cointelegraph'])
        for now, item in ((at('2026-11-27T05:39:00+00:00'), self.reports[1]),   # 台灣 13:39
                          (at('2026-11-27T05:45:00+00:00'), dict(self.reports[1], id='CoinDesk-edit', title=COINDESK_EDIT)),
                          (at('2026-11-27T14:19:00+00:00'), self.reports[2])):  # 台灣 22:19（含每日整理時段）
            with self.subTest(item=item['id']):
                state = json.loads(json.dumps(state))
                self.run_at(now, [item], state).assert_not_called()
                self.assertIn(item['id'], state['seen'])  # 記為已處理，歷史過期後也不會再冒出來
        # 送出後 30 小時，第四家媒體才報同一件事：歷史紀錄仍保留這個里程碑，不再推送。
        late = dict(self.reports[2], id='Late', source='Late', url='https://example.invalid/late',
                    published=at('2026-11-28T03:30:00+00:00'))
        state = json.loads(json.dumps(state))
        self.run_at(at('2026-11-28T04:34:00+00:00'), [late], state).assert_not_called()
        self.assertIn('Late', state['seen'])
        # 一般新聞的歷史仍只保留 24 小時。
        from news_verified_context import keep_history
        self.assertFalse(keep_history({'title': 'UK regulator plans tighter DeFi rules', 'date': '2026-11-26T22:34:00+00:00'},
                                      at('2026-11-28T04:34:00+00:00')))

    def test_existing_stage_guards_still_hold(self):
        for a, b in (('Mercado Bitcoin reopens after $49 million hack, no withdrawal timeline',
                      'Mercado Bitcoin resumes cash withdrawals after $49 million hack'),
                     ('Bitget pauses withdrawals after breach', 'Bitget resumes withdrawals after breach')):
            with self.subTest(a=a):
                left = row(a, '', 'https://example.invalid/a', 'A', self.reports[0]['published'])
                right = row(b, '', 'https://example.invalid/b', 'B', self.reports[0]['published'] + timedelta(hours=2))
                self.assertFalse(editorial.same_service_milestone(left, right))
                self.assertFalse(news.same_news_event(left, right))


if __name__ == '__main__':
    unittest.main()
