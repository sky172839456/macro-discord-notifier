"""2026-11-27 覆核：功能報導、事後檢討、合作、監管引用舊駭案被當成【重大快訊】。

真實誤發：CoinDesk「Tether 凍結被盜資產只要幾分鐘，追回要幾年」（1575814650329829427）、
CoinDesk「Bybit 14 億美元駭案事後檢討完成，但你看不到」（1576237458075557919，2025 年舊案）、
Cointelegraph「日本加密資安組織找 SEAL 加快駭案應變」（1575744182834692107）、
Decrypt／Cointelegraph「英國 FCA 擬定 DeFi 規則時引用幣安駭案」（1575391894651801632、1575479981914722386）。
資安字眼只是背景時不走重大快訊，但仍可進每日整理；標題本身有新事故或直接服務影響
（被駭、資金被盜、暫停／恢復提款）照舊走重大快訊。比照 test_news_training_not_breaking 的前例。
標題為真實報導；摘要為依原文意思改寫的測試文字。測試不連網、不送 Discord。
"""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import content_contract
import crypto_news_notifier as news
import news_auto_recovery as auto
import news_editorial as editorial
import news_streams as streams
import slim_policy

TETHER = ('Tether can freeze stolen crypto in minutes. Getting it back can take years.',
          'Tether says it has returned $1.28 billion in frozen USDT, but victims may wait years to recover funds.')
NOT_BREAKING = (
    TETHER,
    ("Bybit's $1.4 billion hack postmortem is ready. You won't get to see it.",
     "Bybit's public account still relies on preliminary 2025 forensic reports, and its CTO argued more detail could help attackers."),
    ("Japan's crypto security group taps SEAL to speed up hack response",
     'The partnership follows a third-party data breach that exposed customer email addresses at two Japanese crypto exchanges.'),
    ('UK Regulator Cites Binance Hack as It Plans Tougher DeFi Rules Than US and EU: Report',
     'The FCA plans to require DeFi platforms to be authorized and to keep regulated exchanges from routing UK retail trades to them.'),
    ('UK regulator plans tighter DeFi rules, citing $6.3B Binance hack: Report',
     'North Korea-linked hackers used DeFi protocols to launder stolen Binance funds, while US prosecutors moved to recover more than $1.1 billion in crypto.'),
    # 同類的其他寫法
    ('Lessons from the 2025 Bybit hack for exchange cold wallets',
     'Security teams reviewed how the exchange signed transactions.'),
    ('Two years after the Ronin bridge hack, Sky Mavis rebuilds its crypto validator set',
     'The network now runs 21 validators.'),
    ('SEC cites Bybit hack in crypto custody guidance',
     'The guidance asks custodians to document wallet controls.'),
    ('Police still tracing funds from 2024 DMM Bitcoin hack',
     'Investigators say the stolen bitcoin moved through mixers.'),
)

STILL_BREAKING = (
    ('Exchange Acme hacked, $40 million drained', 'Attackers drained $40 million from the hot wallet on Friday.'),
    ('Binance halts withdrawals after $6.3B exploit', 'Binance halted all withdrawals after attackers drained $6.3 billion.'),
    # 「四週後」但標題本身是提款全面恢復＝直接服務影響（同一里程碑只發一次另見 withdrawal_milestone 測試）
    ('Binance completes withdrawal recovery four weeks after $6.3B hack',
     'The exchange said all withdrawals suspended after the October hack are now available again.'),
    # 合作／監管／「幾個月後」字眼，但標題本身是新事故
    ('Exchange Acme taps Chainalysis after hackers drain $12 million', 'Hackers drained $12 million from the exchange on Monday.'),
    ('UK regulator warns users after exchange Acme hacked for $30 million', 'The FCA said the exchange was hacked on Tuesday.'),
    ('Months after the Bybit hack, Lazarus drains $50 million from exchange Acme', 'Attackers drained $50 million from Acme hot wallets.'),
    # 往年舊案，但標題是具體新扣押（比照培訓前例的新處置）
    ('Police seize $5 million linked to 2024 DMM Bitcoin hack', 'Authorities seized the stolen bitcoin from wallets tied to the suspects.'),
)


class SecurityContextNotBreakingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 27, 10, 5, tzinfo=timezone.utc)  # 台灣 11/27（五）18:05
        env = patch.dict(os.environ, {'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1', 'NEWS_SPLIT_STREAMS': '1',
                                      'MATERIAL_INBOX_ENABLED': '0',
                                      'DISCORD_CRYPTO_NEWS_WEBHOOK_URL': 'https://crypto.invalid',
                                      'DISCORD_FINANCE_NEWS_WEBHOOK_URL': 'https://finance.invalid',
                                      'DISCORD_LOG_WEBHOOK_URL': ''})
        env.start(); self.addCleanup(env.stop)
        offline = patch.object(news, 'translate_text', side_effect=ValueError('tests never call a translator'))
        offline.start(); self.addCleanup(offline.stop)

    def row(self, title, summary, key='a', **extra):
        return {'id': key, 'title': title, 'summary': summary, 'published': self.now - timedelta(minutes=5),
                'url': 'https://example.invalid/' + key, 'source': 'CoinDesk', 'official': False,
                'category': news.category_for(title + ' ' + summary), **extra}

    def test_features_partnerships_regulation_postmortems_are_not_breaking_in_both_modes(self):
        for mode in ('1', '0'):
            with patch.dict(os.environ, {'NEWS_AUTO_RECOVERY': mode}):
                for title, summary in NOT_BREAKING:
                    with self.subTest(mode=mode, title=title):
                        row = self.row(title, summary)
                        self.assertTrue(editorial.security_context_only(row))
                        self.assertFalse(editorial.training_or_event_only(row))  # 不是套用培訓規則
                        self.assertFalse(editorial.safety_candidate(row))
                        self.assertNotEqual(editorial.event_kind(row), 'safety')
                        self.assertFalse(slim_policy.material_news(row))
                        self.assertNotEqual(row['category']['priority'], 'critical')

    def test_they_stay_eligible_for_the_daily_digest(self):
        for title, summary in NOT_BREAKING:
            with self.subTest(title=title):
                self.assertIsNone(auto.selection_reason(self.row(title, summary), self.now))

    def test_new_incidents_and_direct_service_impact_stay_breaking_in_both_modes(self):
        for mode in ('1', '0'):
            with patch.dict(os.environ, {'NEWS_AUTO_RECOVERY': mode}):
                for title, summary in STILL_BREAKING:
                    with self.subTest(mode=mode, title=title):
                        row = self.row(title, summary)
                        self.assertFalse(editorial.security_context_only(row))
                        self.assertTrue(editorial.safety_candidate(row))
                        self.assertTrue(slim_policy.material_news(row))
                        self.assertEqual(row['category']['key'], 'security')
                        self.assertEqual(row['category']['priority'], 'critical')

    def test_current_incident_in_the_summary_keeps_safety(self):
        row = self.row(TETHER[0], TETHER[1] + ' A new exploit drains wallets at exchange Acme today.')
        self.assertFalse(editorial.security_context_only(row))
        self.assertTrue(slim_policy.material_news(row))

    def test_coindesk_feed_row_is_normal_security_news(self):
        rss = ('<rss><channel><item><title>' + TETHER[0] + '</title><description>' + TETHER[1] + '</description>'
               '<link>https://www.coindesk.com/business/2026/11/27/tether-can-freeze-stolen-crypto-in-minutes-getting-it-back-can-take-years</link>'
               '<pubDate>Fri, 27 Nov 2026 10:00:00 +0000</pubDate></item></channel></rss>')
        rows = news.parse_feed(rss, {'name': 'CoinDesk', 'official': False})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['category']['key'], 'security')
        self.assertEqual(rows[0]['category']['priority'], 'normal')
        self.assertFalse(auto.material_news(rows[0]))
        self.assertIsNone(auto.selection_reason(rows[0], self.now))

    def test_production_path_feature_waits_for_digest_while_new_hack_is_urgent(self):
        def stamped(key, title, summary, title_zh, summary_zh):
            item = self.row(title, summary, key=key, title_zh=title_zh, summary_zh_points=[summary_zh],
                            auto_copy_version=2, summary_basis='rss', summary_check_source=summary)
            return content_contract.stamp(item, [{'source': summary, 'zh': summary_zh}])

        def run(now, rows, state):
            with patch.object(news, 'load_state', return_value=state), patch.object(news, 'save_state'), \
                 patch.object(news, 'fetch_all', return_value=(rows, [('mock', len(rows), None)])), \
                 patch.object(streams, 'fetch_finance', return_value=([], [('finance', 0, None)])), \
                 patch.object(news, 'send_discord') as send:
                news.run(now)
            return send

        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            feature = stamped('tether', *TETHER, 'Tether幾分鐘內就能凍結被盜加密資產，但追回可能要花上數年',
                              'Tether表示已歸還12.8億美元遭凍結的USDT，但受害者可能要等數年才能追回資金。')
            hack = stamped('hack', *STILL_BREAKING[0], '交易所Acme遭駭，4000萬美元被盜', '攻擊者週五從熱錢包盜走4000萬美元。')
            state = {'initialized': True, 'finance_initialized': True, 'seen': {}, 'pending': []}
            send = run(self.now, [feature, hack], state)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[0], 'https://crypto.invalid')
            self.assertEqual([r['id'] for r in send.call_args.kwargs['source_items']], ['hack'])
            self.assertEqual([r['id'] for r in state['pending']], ['tether'])
            # 台灣 20:05 每日整理：功能報導進一般整理，不是快訊。
            state = json.loads(json.dumps(state))
            send = run(self.now + timedelta(hours=2), [feature, hack], state)
            self.assertEqual(send.call_count, 1)
            self.assertEqual([r['id'] for r in send.call_args.kwargs['source_items']], ['tether'])
            self.assertIn('tether', state['stream_digest_progress']['crypto']['ids'])


if __name__ == '__main__':
    unittest.main()
