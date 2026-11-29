"""2026-11-29 本人選「新聞卡精簡」：分行、分隔線留著，其他重複的字拿掉。

幣圈有事／全球錢線送出的卡：
- 標題不再有【市場新聞】【重大快訊】等前綴、不重複「快訊」「媒體報導」「延後整理」。
- 不放作者列 W Viewture、不放 embed 時間（訊息本身已顯示送出時間）。
- 來源時間只寫一行「📅 原文發布」，晚發在同一行括號註明。
- 全球錢線不再每天附同一句閱讀提示；彙整標題加星期。
其他頻道（每日行情等）維持原樣。
"""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import crypto_news_notifier as news
import slim_policy
from notification_format import apply_delivery_format
from notification_quality import news_time_copy

PUBLISHED = datetime(2026, 11, 27, 13, 24, tzinfo=timezone.utc)  # 台灣 21:24


def row(**extra):
    base = dict(id='x1', title='Exchange X halts withdrawals after exploit',
                title_zh='Exchange X 遭攻擊後暫停提款',
                summary='Exchange X said all withdrawals are paused during the investigation.',
                summary_zh_points=['Exchange X 表示調查期間暫停所有提款。'],
                source='Decrypt', official=False, url='https://decrypt.example/x-halts-withdrawals',
                published=PUBLISHED, auto_copy_version=1,
                category=next(c for c in news.CATEGORIES if c['key'] == 'security'))
    base.update(extra)
    return base


def delivered(card, channel='crypto_news'):
    with patch.dict(os.environ, {'SLIM_NOTIFICATIONS': '1'}):
        return apply_delivery_format(card, channel)


class NewsTimeLine(unittest.TestCase):
    def test_on_time_has_no_delay_note(self):
        line, late = news_time_copy(PUBLISHED, PUBLISHED + timedelta(minutes=4))
        self.assertEqual(line, '📅 原文發布：11/27 21:24')
        self.assertFalse(late)

    def test_late_is_noted_once_in_the_same_line(self):
        line, late = news_time_copy(PUBLISHED, PUBLISHED + timedelta(minutes=55))
        self.assertEqual(line, '📅 原文發布：11/27 21:24（約55分鐘後整理）')
        self.assertTrue(late)
        line, _ = news_time_copy(PUBLISHED, PUBLISHED + timedelta(hours=21))
        self.assertEqual(line, '📅 原文發布：11/27 21:24（約21小時後整理）')


class SingleNewsCard(unittest.TestCase):
    def build(self, minutes, urgent, channel='crypto_news', prefix=None):
        with patch.object(slim_policy, 'material_news', return_value=urgent):
            card = slim_policy.news_card(row(), now=PUBLISHED + timedelta(minutes=minutes))
        card['title'] = (prefix or '') + card['title']
        return delivered(card, channel)

    def assert_trimmed(self, card):
        self.assertFalse(card['title'].startswith('【'), card['title'])
        self.assertNotIn('author', card)
        self.assertNotIn('timestamp', card)
        self.assertNotIn('媒體報導', card['title'])
        self.assertNotIn('延後整理', card['title'])
        value = card['fields'][0]['value']
        self.assertTrue(value.startswith('媒體報導｜[Decrypt](https://decrypt.example/x-halts-withdrawals)'), value)
        self.assertNotIn('本次整理時間', value)
        self.assertNotIn('補發', value)
        self.assertNotIn('請留意原始時間', value)
        self.assertEqual(card['footer']['text'], '台灣時間｜不構成投資建議')

    def test_fresh_urgent_card_says_flash_once_and_stays_red(self):
        card = self.build(4, True, prefix='【重大快訊】 ')
        self.assert_trimmed(card)
        self.assertRegex(card['title'], r'^<:wv_risk:\d+> 快訊｜資安事件｜Exchange X')
        self.assertEqual(card['title'].count('快訊'), 1)
        self.assertEqual(card['color'], 0xB95A65)  # 仍是紅色
        self.assertTrue(card['fields'][0]['value'].endswith('📅 原文發布：11/27 21:24'))

    def test_late_urgent_card_has_delay_only_in_time_line(self):
        card = self.build(55, True, prefix='【市場新聞】 ')
        self.assert_trimmed(card)
        self.assertRegex(card['title'], r'^<:wv_note:\d+> 資安事件｜Exchange X')
        self.assertNotIn('快訊', card['title'])
        self.assertTrue(card['fields'][0]['value'].endswith('📅 原文發布：11/27 21:24（約55分鐘後整理）'))

    def test_finance_urgent_card_is_trimmed_too(self):
        card = self.build(4, True, channel='finance_news', prefix='【金融快訊】 ')
        self.assert_trimmed(card)
        self.assertRegex(card['title'], r'^<:wv_risk:\d+> 快訊｜')
        self.assertNotIn('閱讀提示', str(card))

    def test_analysis_marked_once_in_title(self):
        with patch('news_editorial.signed_analysis', return_value=True), \
             patch.object(slim_policy, 'material_news', return_value=False):
            card = slim_policy.news_card(row(), now=PUBLISHED + timedelta(minutes=4))
        self.assertIn('分析｜Exchange X', card['title'])
        self.assertTrue(card['fields'][0]['value'].startswith('分析／專欄｜[Decrypt]'))


class DigestCard(unittest.TestCase):
    def test_digest_keeps_line_breaks_and_separators_but_drops_repeats(self):
        rows = [row(id='a', url='https://decrypt.example/a'),
                row(id='b', url='https://decrypt.example/b', title_zh='Exchange Y 遭攻擊後暫停提款',
                    title='Exchange Y halts withdrawals after exploit')]
        now = datetime(2026, 11, 27, 12, 4, tzinfo=timezone.utc)
        card = slim_policy.digest_card(rows, now)
        card['title'] = '【加密新聞】 🪙 幣圈有事｜11/27（五）'
        out = delivered(card)
        self.assertEqual(out['title'], '🪙 幣圈有事｜11/27（五）')
        self.assertNotIn('author', out)
        self.assertNotIn('timestamp', out)
        self.assertNotIn('媒體報導', out['description'])
        # 本人要留著的：每則分行、每則之間的分隔線、來源與原文時間各一行。
        self.assertIn('──────', out['description'])
        self.assertIn('\n🔗 [Decrypt](https://decrypt.example/a)\n📅 原文發布：11/27 21:24', out['description'])
        self.assertIn('**01｜', out['description'])
        self.assertIn('**02｜', out['description'])
        self.assertIn('不構成投資建議', out['footer']['text'])


class OtherChannelsUnchanged(unittest.TestCase):
    def test_daily_market_keeps_brand_author_and_category(self):
        out = delivered({'title': '📊 市場情報｜11/27（週五）', 'description': 'x', 'fields': []}, 'daily_market')
        self.assertTrue(out['title'].startswith('【每日行情】'))
        self.assertEqual(out['author']['name'], 'W Viewture')
        self.assertIn('timestamp', out)


if __name__ == '__main__':
    unittest.main()
