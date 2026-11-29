"""2026-11-26 全球錢線每日整理 04、05 是同一篇 CNBC（訊息 1575482468474167379）。

CNBC 改了標題（21:47「rose to 3.8%... rate hike」→ 22:11「accelerated to 3.8%... 2027」），摘要相同，
兩個版本各占一格。同一篇＝正規化後網址相同：同一輪只留最新版本、舊版 ID 一起記為已處理；
已送出過的網址不再占名額（重大內容變動的「來源更新」快訊照既有規則）。
不同網址的同主題報導照常保留；名額空出來也不補件。
跨頻道：同一網址在加密與金融兩個頻道合計只占一格，由最新版本的標題決定頻道。
測試照正式設定（嚴格內容檢查開啟）跑，不連網、不送 Discord。
"""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import content_contract
import crypto_news_notifier as news
import news_streams as streams
from news_dedupe import article_key
from news_editorial import history_row

NOW = datetime(2026, 11, 26, 12, 30, tzinfo=timezone.utc)  # 台灣 11/26（四）20:30，每日整理時段
CNBC = 'https://www.cnbc.com/2026/11/25/pce-inflation-report-october-2026.html'
SUMMARY = ('The personal consumption expenditures price index rose 3.8% from a year earlier, '
           'keeping pressure on the Fed to raise interest rates.')
SUMMARY_ZH = '個人消費支出物價指數年增3.8%，聯準會面臨升息壓力。'
OLDER = ("Fed's preferred inflation gauge rose to 3.8% in October, likely locking in a rate hike",
         '聯準會偏好的通膨指標十月升至3.8%，很可能確定升息')
NEWER = ("Fed's preferred inflation gauge accelerated to 3.8% in October, raising stakes for central bank in 2027",
         '聯準會偏好的通膨指標十月加速至3.8%，央行2027年壓力升高')
OTHER = ('Fed officials signal more rate hikes after hot October inflation data',
         '聯準會官員在十月通膨數據偏熱後暗示將進一步升息',
         'Several Fed officials said interest rates may need to rise further.',
         '多位聯準會官員表示利率可能需要進一步上升。')


def stamped(row, summary_zh):
    row.update(summary_zh_points=[summary_zh], auto_copy_version=2, summary_basis='rss',
               summary_check_source=row['summary'])
    return content_contract.stamp(row, [{'source': row['summary'], 'zh': summary_zh}])


def finance_row(key, title, title_zh, url=CNBC, published=None, summary=SUMMARY, summary_zh=SUMMARY_ZH):
    row = {'id': key, 'title': title, 'title_zh': title_zh, 'summary': summary, 'url': url,
           'published': published or NOW - timedelta(hours=20), 'source': 'CNBC經濟', 'official': False, 'stream': 'finance'}
    topic = streams.finance_topic(row)
    row.update(category=topic['category'], transmission=topic['copy'])
    return stamped(row, summary_zh)


class ArticleKeyTests(unittest.TestCase):
    def test_url_variants_of_one_article_share_a_key(self):
        base = article_key(CNBC)
        for variant in (
            'http://CNBC.com/2026/11/25/pce-inflation-report-october-2026.html/',
            CNBC + '?utm_source=rss&utm_medium=feed&utm_campaign=x#comments',
            CNBC + '?__source=newsletter&mod=rss&fbclid=abc',
            'https://www.cnbc.com/amp/2026/11/25/pce-inflation-report-october-2026.html',
            'https://www.cnbc.com/2026/11/25/pce-inflation-report-october-2026.amp.html',
            CNBC + '?amp=1', CNBC + '?outputType=amp',
        ):
            with self.subTest(variant=variant):
                self.assertEqual(article_key(variant), base)
        self.assertEqual(article_key('https://cointelegraph.com/news/binance-x/amp'),
                         article_key('https://cointelegraph.com/news/binance-x?utm_source=rss_feed'))

    def test_identity_parameters_paths_and_hosts_stay_distinct(self):
        self.assertNotEqual(article_key('https://example.com/story?id=1'), article_key('https://example.com/story?id=2'))
        self.assertEqual(article_key('https://example.com/story?b=2&a=1'), article_key('https://example.com/story?a=1&b=2'))
        self.assertNotEqual(article_key(CNBC), article_key(CNBC.replace('pce-inflation', 'pce-reaction')))
        self.assertNotEqual(article_key(CNBC), article_key(CNBC.replace('cnbc.com', 'cnbc.example')))
        self.assertEqual(article_key(''), '')
        self.assertEqual(article_key(None), '')


class SameArticleOneSlotTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'NEWS_SPLIT_STREAMS': '1', 'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1',
                                      'CONTENT_PREFLIGHT_STRICT': '1', 'MATERIAL_INBOX_ENABLED': '0',
                                      'DISCORD_CRYPTO_NEWS_WEBHOOK_URL': 'https://crypto.invalid',
                                      'DISCORD_FINANCE_NEWS_WEBHOOK_URL': 'https://finance.invalid',
                                      'DISCORD_LOG_WEBHOOK_URL': ''})
        env.start(); self.addCleanup(env.stop)
        offline = patch.object(news, 'translate_text', side_effect=ValueError('tests never call a translator'))
        offline.start(); self.addCleanup(offline.stop)

    def state(self, **extra):
        return {'initialized': True, 'finance_initialized': True, 'seen': {}, 'pending': [], **extra}

    def run_rows(self, state, finance=(), crypto=(), now=NOW):
        with patch.object(news, 'load_state', return_value=state), patch.object(news, 'save_state'), \
             patch.object(news, 'fetch_all', return_value=(list(crypto), [('mock', len(crypto), None)])), \
             patch.object(streams, 'fetch_finance', return_value=(list(finance), [('finance', len(finance), None)])), \
             patch.object(news, 'send_discord') as send:
            news.run(now)
        return send

    def test_cnbc_headline_edit_takes_one_digest_slot_and_newest_version_wins(self):
        older = finance_row('older', *OLDER, published=datetime(2026, 11, 25, 13, 47, tzinfo=timezone.utc))
        newer = finance_row('newer', *NEWER, published=datetime(2026, 11, 25, 14, 11, tzinfo=timezone.utc))
        state = self.state()
        send = self.run_rows(state, finance=[older, newer])
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0], 'https://finance.invalid')
        self.assertEqual([r['id'] for r in send.call_args.kwargs['source_items']], ['newer'])
        card = json.dumps(send.call_args.args[1], ensure_ascii=False)
        self.assertIn(NEWER[1], card)
        self.assertNotIn(OLDER[1], card)
        self.assertEqual(state['stream_digest_progress']['finance']['ids'], ['newer'])
        self.assertEqual(set(state['seen']), {'older', 'newer'})
        self.run_rows(json.loads(json.dumps(state)), finance=[older, newer]).assert_not_called()

    def test_cached_older_copy_with_tracking_query_is_replaced_by_fetched_update(self):
        older = finance_row('older', *OLDER, url=CNBC + '?utm_source=rss&__source=newsletter',
                            published=datetime(2026, 11, 25, 13, 47, tzinfo=timezone.utc))
        newer = finance_row('newer', *NEWER, url='https://www.cnbc.com/amp/2026/11/25/pce-inflation-report-october-2026.html',
                            published=datetime(2026, 11, 25, 14, 11, tzinfo=timezone.utc))
        state = self.state(pending=[news.serialize_pending(older)])
        send = self.run_rows(state, finance=[newer])
        self.assertEqual(send.call_count, 1)
        self.assertEqual([r['id'] for r in send.call_args.kwargs['source_items']], ['newer'])
        self.assertNotIn(OLDER[1], json.dumps(send.call_args.args[1], ensure_ascii=False))
        self.assertEqual(set(state['seen']), {'older', 'newer'})
        self.assertEqual(state['pending'], [])

    def test_different_articles_on_the_same_topic_are_both_kept(self):
        pce = finance_row('pce', *NEWER)
        reaction = finance_row('reaction', OTHER[0], OTHER[1], url=CNBC.replace('pce-inflation-report', 'fed-officials-react-to-pce'),
                               summary=OTHER[2], summary_zh=OTHER[3])
        state = self.state()
        send = self.run_rows(state, finance=[pce, reaction])
        delivered = [r['id'] for call in send.call_args_list for r in call.kwargs['source_items']]
        self.assertEqual(sorted(delivered), ['pce', 'reaction'])
        text = json.dumps([call.args[1] for call in send.call_args_list], ensure_ascii=False)
        self.assertIn(NEWER[1], text)
        self.assertIn(OTHER[1], text)

    def test_url_already_delivered_never_takes_a_second_digest_slot(self):
        older = finance_row('older', *OLDER, published=datetime(2026, 11, 25, 13, 47, tzinfo=timezone.utc))
        newer = finance_row('newer', *NEWER, published=datetime(2026, 11, 25, 14, 11, tzinfo=timezone.utc))
        delivered_at = datetime(2026, 11, 25, 14, 0, tzinfo=timezone.utc)  # 昨晚 22:00 已在整理中送出舊版
        state = self.state(seen={'older': '2026-11-25'}, headline_history=[history_row(older, delivered_at)])
        send = self.run_rows(state, finance=[newer])
        send.assert_not_called()
        self.assertIn('newer', state['seen'])
        self.assertNotIn('finance', {k: v for k, v in state.get('stream_digest_progress', {}).items() if v['ids']})

    def test_urgent_source_update_to_a_delivered_url_keeps_the_labelled_path(self):
        now = NOW - timedelta(hours=4, minutes=30)  # 台灣 16:00，非整理時段
        title = 'Exchange Acme hack losses rise to $90 million'
        first = {'id': 'first', 'title': 'Exchange Acme hacked, $40 million drained', 'title_zh': '交易所Acme遭駭，4000萬美元被盜',
                 'summary': 'Attackers drained $40 million from the hot wallet.', 'url': 'https://example.com/acme-hack',
                 'published': now - timedelta(hours=3), 'source': 'Decrypt', 'official': False}
        update = dict(first, id='update', title=title, title_zh='交易所Acme駭客事件損失升至9000萬美元',
                      summary='The exchange said losses rose to $90 million.', published=now - timedelta(minutes=5))
        rows = []
        for row, zh in ((first, '攻擊者從熱錢包盜走4000萬美元。'), (update, '該交易所表示損失升至9000萬美元。')):
            row['category'] = news.category_for(row['title'] + ' ' + row['summary'])
            rows.append(stamped(row, zh))
        state = self.state(seen={'first': '2026-11-26'}, headline_history=[history_row(rows[0], now - timedelta(hours=2))])
        send = self.run_rows(state, crypto=[rows[1]], now=now)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0], 'https://crypto.invalid')
        self.assertTrue(send.call_args.kwargs['source_items'][0]['source_update'])

    def test_same_url_across_channels_takes_one_slot_in_the_newest_versions_channel(self):
        finance_version = finance_row('finance-version', *OLDER, published=datetime(2026, 11, 25, 13, 47, tzinfo=timezone.utc))
        crypto_version = {'id': 'crypto-version', 'title': "Bitcoin slides as Fed's preferred inflation gauge accelerates to 3.8%",
                          'title_zh': 'Bitcoin在聯準會偏好的通膨指標加速至3.8%之際下滑', 'summary': SUMMARY, 'url': CNBC + '?mod=rss',
                          'published': datetime(2026, 11, 25, 14, 11, tzinfo=timezone.utc), 'source': 'CNBC經濟',
                          'official': False, 'stream': 'finance'}
        crypto_version['category'] = news.category_for(crypto_version['title'] + ' ' + SUMMARY)
        crypto_version = stamped(crypto_version, SUMMARY_ZH)
        self.assertEqual(streams.stream_for(crypto_version), 'crypto')
        state = self.state()
        send = self.run_rows(state, finance=[finance_version, crypto_version])
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0], 'https://crypto.invalid')
        self.assertEqual(set(state['seen']), {'finance-version', 'crypto-version'})
        # 反過來：金融頻道已送出這篇，之後換成加密標題的版本也不再送到加密頻道。
        state = self.state(seen={'finance-version': '2026-11-25'},
                           headline_history=[history_row(finance_version, datetime(2026, 11, 25, 14, 0, tzinfo=timezone.utc))])
        self.run_rows(state, finance=[crypto_version]).assert_not_called()
        self.assertIn('crypto-version', state['seen'])

    def test_freed_slot_is_not_padded_later_that_evening(self):
        rows = [finance_row('older', *OLDER, published=datetime(2026, 11, 25, 13, 47, tzinfo=timezone.utc)),
                finance_row('newer', *NEWER, published=datetime(2026, 11, 25, 14, 11, tzinfo=timezone.utc)),
                finance_row('reaction', OTHER[0], OTHER[1], url=CNBC.replace('pce-inflation-report', 'fed-officials-react-to-pce'),
                            summary=OTHER[2], summary_zh=OTHER[3])]
        state = self.state()
        send = self.run_rows(state, finance=rows)
        self.assertEqual(sorted(r['id'] for call in send.call_args_list for r in call.kwargs['source_items']), ['newer', 'reaction'])
        self.assertTrue(state['stream_digest_progress']['finance']['closed'])
        late = finance_row('late', 'Fed signals rate path after hot inflation data', '聯準會在通膨數據偏熱後釋出利率路徑訊號',
                           url=CNBC.replace('pce-inflation-report', 'fed-rate-path'), summary=OTHER[2], summary_zh=OTHER[3],
                           published=NOW + timedelta(minutes=20))
        self.run_rows(json.loads(json.dumps(state)), finance=[late], now=NOW + timedelta(minutes=30)).assert_not_called()


if __name__ == '__main__':
    unittest.main()
