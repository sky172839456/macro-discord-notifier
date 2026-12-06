"""2026-12-06 本人選「照建議改」：
1. 全球錢線放寬到「市場會討論的大事」：人物動向、企業大事、各國經濟數據；評論、預測、預告不收，
   美國已有總經卡的數據不重複；每天依重要性排、同一主角一天一格。
2. 加密卡四個問題：專題回顧發成快訊、價格跌破被當資安、詐騙起訴被當交易所重大快訊、
   同一件事在整理佔兩格、標題尾巴只丟人名。

實例（12/6 讀回 DC 與 CNBC RSS）：12/2 CNBC〈Warren Buffett … dies at age 96〉被篩掉，
全球錢線 11/27～12/5 九天有五天沒發。
"""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import crypto_news_notifier as news
import news_auto_recovery as auto
import news_editorial as editorial
import news_streams as streams
import slim_policy

NOW = datetime(2026, 12, 5, 12, 4, tzinfo=timezone.utc)  # 12/5（六）20:04 台灣
ENV = {'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1', 'NEWS_SPLIT_STREAMS': '1',
       'DISCORD_CRYPTO_NEWS_WEBHOOK_URL': 'https://crypto.invalid', 'DISCORD_FINANCE_NEWS_WEBHOOK_URL': 'https://finance.invalid'}


def key(title, summary=''):
    topic = streams.finance_topic({'title': title, 'summary': summary})
    return topic and topic['category']['key']


class FinanceScopeTests(unittest.TestCase):
    def setUp(self):
        p = patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)

    def test_big_people_company_and_data_news_now_reach_the_finance_digest(self):
        cases = {
            'Warren Buffett, the billionaire sage of investing, dies at age 96': 'finance_people',
            "Trump says he received phone call from Warsh ahead of Fed meeting": 'finance_people',
            'Jensen Huang to testify at closed-door House Intelligence hearing Dec. 10, committee says': 'finance_people',
            'Nvidia delays 10-Q report, investigates ex-sales chief for relationship with customer': 'finance_corporate',
            'Anthropic to join Nasdaq-100 Index under fast-entry rules for newly listed companies': 'finance_corporate',
            'Neoclouds, chip stocks plunge as WSJ reports OpenAI fourth-quarter revenue weakness': 'finance_corporate',
            'Tesla launches Cybercab robotaxi rides in Miami': 'finance_corporate',
            'Euro zone inflation eases from three-year high — but rate hike still looms': 'finance_data',
            "Australia's growth slows to more than 1-year low at 1.9% in third quarter, missing estimates": 'finance_data',
            'South Korea exports more than double in November as chip shipments surge 265%': 'finance_data',
            'Private companies added 76,000 jobs in November, close to expectations': 'finance_data',
        }
        for title, expected in cases.items():
            self.assertEqual(key(title), expected, title)

    def test_commentary_teasers_lifestyle_and_us_macro_duplicates_stay_out(self):
        for title in [
            "Bill Ackman sees a ‘bull run’ to end 2026",
            'Odds that Jensen Huang departs Nvidia again rise after congressional testimony',
            'I sat behind Jensen Huang. Today, he was the loneliest man in Washington',
            'What Huang said. What senators asked: Visualization',
            "Tesla CEO Elon Musk warns of Cybercab risks: ‘Taxi life is a hard life’",
            'Tesla teases Miami Cybercab robotaxi launch with gold two-seater',
            "Jensen Huang's Nvidia return shows the U.S.-China AI race is about more than chips",
            "Amazon’s open-weight AI debut, Nvidia’s Nemotron update mark U.S. bid to attract developers",
            'Gen Z is more likely to bet on sports than invest, poll finds',
            "Top Chinese golf courses shut abruptly in 'biggest scale' crackdown",
            'AI is changing the labor market — even if it’s not killing jobs',
            'Global economy to add 89 million net new jobs by 2032 — but worker skills gap looms',
            # 美國職缺、零售、GDP 已有總經結果卡。
            'Job openings rose in October to highest level in more than two years',
            'Retail sales rose 0.4% in November',
            'The big November jobs report will be released Friday. Here\'s what to expect',
        ]:
            self.assertIsNone(key(title), title)

    def test_existing_four_topics_keep_their_classification(self):
        self.assertEqual(key('India’s central bank hikes rates by a sharper-than-expected 50 basis points as inflation risks rise'), 'finance_policy')
        self.assertEqual(key('TSMC adds $100 billion to Arizona chipmaking buildout ahead of Trump speech',
                             'The chipmaker is expanding its investment in U.S. factories.'), 'finance_technology')
        self.assertEqual(key("Jobs market hits the brakes with 'shocking' 6,000 drop in November, clouding the picture for the Fed",
                             'Payrolls fell as the Fed weighs interest rates.'), 'finance_policy')
        # 沒有利率背景的美國就業報導，總經非農卡已發，不另進經濟數據。
        self.assertIsNone(key("Jobs market hits the brakes with 'shocking' 6,000 drop in November"))
        self.assertEqual(key('Bank liquidity crisis triggers rescue'), 'finance_banking')
        self.assertIsNone(key('Musk shows off new sunglasses'))

    def row(self, title, hours, rid, summary=''):
        topic = streams.finance_topic({'title': title, 'summary': summary})
        return {'id': rid, 'title': title, 'summary': summary, 'published': NOW - timedelta(hours=hours),
                'category': topic['category'], 'stream': 'finance'}

    def test_digest_ranks_big_events_first_and_keeps_one_slot_per_subject(self):
        rows = [
            self.row('Jensen Huang testimony shows national security commitment, Nvidia says', 5.2, 'pr'),
            self.row('Nvidia delays 10-Q report, investigates ex-sales chief for relationship with customer', 4, '10q'),
            self.row('Anthropic to join Nasdaq-100 Index under fast-entry rules for newly listed companies', 1, 'ndx'),
            self.row('Warren Buffett, the billionaire sage of investing, dies at age 96', 9, 'buffett'),
            self.row("Jobs market hits the brakes with 'shocking' 6,000 drop in November, clouding the picture for the Fed", 2, 'jobs',
                     'Payrolls fell as the Fed weighs interest rates.'),
            self.row('Trump says he received phone call from Warsh ahead of Fed meeting', 3, 'warsh'),
        ]
        picked = [r['id'] for r in streams.finance_digest_rows(rows)]
        self.assertEqual(picked[0], 'jobs')                      # 政策利率最先
        self.assertEqual(set(picked[1:3]), {'buffett', 'warsh'})  # 過世與聯準會主席其次
        self.assertIn('10q', picked)
        self.assertNotIn('pr', picked)                           # 同一主角（Nvidia）只留較新的那則
        self.assertIn('jobs', picked)                            # 標題尾巴「for the Fed」不算主角，不會吃掉 Warsh

    def test_yesterdays_story_follow_up_does_not_take_another_slot(self):
        follow = self.row("Nvidia's 10-Q delay adds to investor anxiety over Huang testimony", 2, 'follow')
        other = self.row('Nvidia to acquire chip startup for $2 billion', 1, 'deal')
        history = [{'title': 'Nvidia delays 10-Q report, investigates ex-sales chief for relationship with customer',
                    'date': (NOW - timedelta(hours=20)).isoformat()}]
        picked = [r['id'] for r in streams.finance_digest_rows([follow, other], history, NOW)]
        self.assertEqual(picked, ['deal'])
        old = [{**history[0], 'date': (NOW - timedelta(hours=40)).isoformat()}]
        self.assertIn('follow', [r['id'] for r in streams.finance_digest_rows([follow], old, NOW)])

    def run_rows(self, crypto, finance, state):
        with patch.object(news, 'load_state', return_value=state), patch.object(news, 'save_state'), \
             patch.object(news, 'fetch_all', return_value=(crypto, [('mock', len(crypto), None)])), \
             patch.object(streams, 'fetch_finance', return_value=(finance, [('finance', len(finance), None)])), \
             patch('content_contract.strict', return_value=False), \
             patch.object(news, 'send_discord') as send:
            news.run(NOW)
        return send

    def ready(self, rid, title, zh, hours, url, finance=False, source='CNBC'):
        row = {'id': rid, 'title': title, 'summary': title, 'title_zh': zh, 'summary_zh_points': [zh],
               'published': NOW - timedelta(hours=hours), 'url': url, 'source': source, 'official': False,
               'auto_copy_version': 2}
        if finance:
            row.update(stream='finance', category=streams.finance_topic(row)['category'], transmission='')
        else:
            row['category'] = news.category_for(title)
        return row

    def test_buffett_day_digest_is_sent_with_one_nvidia_item(self):
        rows = [
            self.ready('buffett', 'Warren Buffett, the billionaire sage of investing, dies at age 96',
                       '巴菲特辭世，享壽 96 歲', 10, 'https://www.cnbc.com/buffett', True),
            self.ready('10q', 'Nvidia delays 10-Q report, investigates ex-sales chief for relationship with customer',
                       'Nvidia 延後提交 10-Q 季報，並調查前銷售主管與客戶的關係', 4, 'https://www.cnbc.com/10q', True),
            self.ready('pr', 'Jensen Huang testimony shows national security commitment, Nvidia says',
                       'Nvidia 表示，黃仁勳的證詞顯示其對國家安全的承諾', 5, 'https://www.cnbc.com/pr', True),
        ]
        state = {'initialized': True, 'finance_initialized': True, 'seen': {}, 'pending': []}
        send = self.run_rows([], rows, state)
        self.assertEqual(send.call_count, 1)
        card = json.dumps(send.call_args.args[1], ensure_ascii=False)
        self.assertEqual(send.call_args.args[0], 'https://finance.invalid')
        self.assertIn('巴菲特辭世', card)
        self.assertIn('https://www.cnbc.com/10q', card)
        self.assertNotIn('https://www.cnbc.com/pr', card)
        self.assertLess(card.index('巴菲特'), card.index('10-Q'))
        self.assertIn('人物動向', card)


THORCHAIN = {'title': 'Exclusive: How THORChain reopened Ether trading after $1.5B Bybit hack',
             'summary': 'After the $1.5 billion Bybit hack, nodes registered to two wallets cast 11 of 19 votes to reopen ether swaps as the hacker moved stolen funds.',
             'url': 'https://cointelegraph.com/features/exclusive-how-thorchain-reopened-ether-trading-after-bybit-hack'}
TRUMP_MEDIA = {'title': 'Trump Media Could Get Rekt as Bitcoin Breaches Estimated Loan Liquidation Levels',
               'summary': 'The Bitcoin index specified in Trump Media’s loan agreement fell below an independently estimated liquidation range.',
               'url': 'https://decrypt.co/384617/trump-media-could-get-rekt-bitcoin-breaches-estimated-loan-liquidation'}
BRONX = {'title': 'Bronx man charged with $6M crypto theft in Coinbase impersonation fraud',
         'summary': 'The suspect and his co-conspirators allegedly stole crypto from more than 50 Coinbase customers by impersonating support staff, federal prosecutors said.',
         'url': 'https://cointelegraph.com/news/bronx-man-charged-with-6m-crypto-theft-in-coinbase-impersonation-fraud'}


class CryptoCardFixTests(unittest.TestCase):
    def setUp(self):
        p = patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)

    def test_feature_retrospective_is_not_breaking_news(self):
        self.assertFalse(slim_policy.material_news(THORCHAIN))
        self.assertEqual(editorial.event_kind(THORCHAIN), 'ordinary')
        # 同樣的字放在一般新聞網址、而且是當下的駭客事件，照舊是快訊。
        live = {'title': 'Exchange X hacked, halts withdrawals after $40 million drained',
                'summary': 'Exchange X confirmed hackers drained $40 million from a hot wallet and halted withdrawals.',
                'url': 'https://cointelegraph.com/news/exchange-x-hacked'}
        self.assertTrue(slim_policy.material_news(live))
        self.assertFalse(slim_policy.material_news({**live, 'url': 'https://cointelegraph.com/features/exchange-x-hacked'}))

    def test_price_level_breach_is_market_not_security(self):
        text = TRUMP_MEDIA['title'] + ' ' + TRUMP_MEDIA['summary']
        self.assertEqual(news.category_for(text)['key'], 'market')
        self.assertFalse(slim_policy.material_news(TRUMP_MEDIA))
        breach = {'title': 'Exchange Y confirms security breach, pauses withdrawals',
                  'summary': 'Exchange Y said attackers breached a hot wallet and withdrawals are paused.',
                  'url': 'https://decrypt.co/1/exchange-y-breach'}
        self.assertEqual(news.category_for(breach['title'] + ' ' + breach['summary'])['key'], 'security')
        self.assertTrue(slim_policy.material_news(breach))

    def test_fraud_prosecution_is_security_news_not_exchange_alert(self):
        category = news.category_for(BRONX['title'] + ' ' + BRONX['summary'])
        self.assertEqual((category['key'], category['label'], category['priority']), ('security', '資安事件', 'normal'))
        self.assertFalse(slim_policy.material_news(BRONX))
        # 抓到人但提款還停著、資金正在凍結追回，仍是讀者要馬上知道的事。
        live = {'title': 'Hackers arrested after draining Exchange Z; withdrawals remain paused',
                'summary': 'Police arrested two suspects after hackers drained $20 million from Exchange Z; withdrawals remain paused.',
                'url': 'https://cointelegraph.com/news/exchange-z'}
        self.assertFalse(editorial.prosecution_only(live))
        self.assertTrue(slim_policy.material_news(live))

    def test_trailing_unexplained_person_is_left_out_of_the_chinese_headline(self):
        row = {'title': 'STRK jumps over 40% as Starknet unveils quantum-resistant L1 plans, adds Nikita Bier',
               'summary': 'Starknet targets a Q1 2027 mainnet launch as crypto industry leaders seek access to undisclosed findings on cryptographic vulnerabilities.'}
        self.assertEqual(editorial.translation_title(row), 'STRK jumps over 40% as Starknet unveils quantum-resistant L1 plans')
        explained = dict(row, summary='Starknet also named former X product head Nikita Bier as an adviser.')
        self.assertEqual(editorial.translation_title(explained), row['title'])
        with patch.object(news, 'translate_text', side_effect=lambda s: '隨著 Starknet 公布量子抗性 L1 計劃，STRK 飆升超過 40%' if 'STRK' in s else '目標在 2027 年第一季推出主網。') as tr:
            result = auto.enrich(dict(row, published=NOW), {}, NOW)
        self.assertNotIn('Nikita', tr.call_args_list[0].args[0])
        self.assertNotIn('Nikita', result['title_zh'])
        self.assertEqual(result['title'], row['title'])  # 英文原標題、去重編號不變

    def test_same_story_from_two_outlets_takes_one_digest_slot_with_both_links(self):
        decrypt = {'id': 'd', 'title': 'Zcash Pumps as Bitcoin Crashes, With a Quantum-Safe Upgrade Due in Weeks',
                   'source': 'Decrypt', 'url': 'https://decrypt.co/384534/zcash-pumps-bitcoin-crashes-quantum-safe-upgrade'}
        coindesk = {'id': 'c', 'title': 'Zcash developers line up quantum-resistant upgrades as NSA urges faster shift',
                    'source': 'CoinDesk', 'url': 'https://www.coindesk.com/tech/2026/12/03/zcash-developers-line-up-quantum-resistant-upgrades'}
        starknet = {'id': 's', 'title': 'STRK jumps over 40% as Starknet unveils quantum-resistant L1 plans, adds Nikita Bier',
                    'source': 'Cointelegraph', 'url': 'https://cointelegraph.com/news/strk'}
        kept = streams.crypto_digest_rows([starknet, decrypt, coindesk])
        self.assertEqual([r['id'] for r in kept], ['s', 'd'])
        self.assertEqual(kept[1]['merged_ids'], ['c'])
        self.assertEqual(kept[1]['related_sources'], [{'source': 'CoinDesk', 'url': coindesk['url']}])
        # 同一主角、不同件事不合併。
        apology = {'id': 'a', 'title': 'Binance CEO apologizes for $6.3B North Korean hack, gives no safety fund timeline',
                   'source': 'CoinDesk', 'url': 'https://www.coindesk.com/a'}
        dust = {'id': 'b', 'title': 'Binance uses Bitcoin dust to serve court order on hackers',
                'source': 'Cointelegraph', 'url': 'https://cointelegraph.com/news/b'}
        self.assertEqual(len(streams.crypto_digest_rows([apology, dust])), 2)
        # 標題數字不同可能是新進展，不合併。
        first = {'id': 'x', 'title': 'BlackRock Bitcoin ETF assets rise 3%', 'source': 'A', 'url': 'https://a.invalid/x'}
        second = {'id': 'y', 'title': 'BlackRock Bitcoin ETF assets rise 5%', 'source': 'B', 'url': 'https://b.invalid/y'}
        self.assertEqual(len(streams.crypto_digest_rows([first, second])), 2)


if __name__ == '__main__':
    unittest.main()
