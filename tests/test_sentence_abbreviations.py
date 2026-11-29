"""2026-11-29：英文斷句不在 Nov.／U.S.／No. 1 這類縮寫切開；孤立的「1，」不能成為一點。

迴歸原文取自 Cointelegraph「Binance completes withdrawal recovery four weeks after $6.3B hack」
（2026-11-26）摘要；舊卡把它拆成「……自十一月開始的分階段撤回恢復。」與「1，當時 Binance……」兩點。
"""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import content_contract as c
import crypto_news_notifier as news
import news_auto_recovery as auto
from notification_quality import checked_translation

DEK = ('The announcement concludes a phased withdrawal recovery that began on Nov. 1, when Binance restored '
       'Bitcoin withdrawals following the record crypto theft.')
GOOD_DEK = '這項公告結束了自11月1日開始的分階段提款恢復，當時 Binance 在創紀錄的加密資產盜竊事件後恢復了 Bitcoin 提款。'
OLD_PARTS = (('The announcement concludes a phased withdrawal recovery that began on Nov.',
              '這項公告結束了自十一月開始的分階段撤回恢復。'),
             ('1, when Binance restored Bitcoin withdrawals following the record crypto theft.',
              '1，當時 Binance 在創紀錄的加密資產盜竊事件後恢復了 Bitcoin 提領。'))
PROTECTED = (
    'Ethereum developers set Jan. 5, Feb. 2, Mar. 3, Apr. 4, Jun. 6, Jul. 7, Aug. 8, Sep. 9, Sept. 30, Oct. 26 and Dec. 15 as dates.',
    'The U.S. and U.K. regulators met Sen. Warren and Rep. Waters about it.',
    'Bitcoin ranked No. 1 again vs. Gold in the survey.',
    'Strategy Inc. bought from Acme Corp. and Beta Ltd. via Gamma Co. Holdings.',
    'Martin Luther King Jr. Day closed Mr. Smith’s and Ms. Lee’s desks while Dr. Chen visited St. Louis.',
    'Some tokens, e.g. Bitcoin, i.e. BTC, rose approx. 3% by 9 a.m. ET.',
    'Inflation rose 3.8% as the exchange lost $6.3B before v2.1.3 shipped with EIP-8037 support.',
    'President Donald J. Trump spoke about crypto.',
)


class SentenceAbbreviationTests(unittest.TestCase):
    def test_real_summary_stays_one_sentence(self):
        self.assertEqual(c.segments(DEK), [DEK])
        self.assertEqual(c.english_sentences(DEK), [DEK])
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            self.assertEqual(auto.source_sentences(DEK), [DEK])
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '0'}):
            long = DEK + ' ' + 'Another long sentence ' + 'x' * 400 + '.'
            self.assertEqual(auto.source_sentences(long)[0], DEK)

    def test_abbreviations_decimals_versions_and_identifiers_do_not_split(self):
        for value in PROTECTED:
            with self.subTest(value=value):
                self.assertEqual(c.english_sentences(value), [value])

    def test_real_sentence_ends_still_split(self):
        for value, count in (('Bitcoin rose 3%. Ether fell 2%.', 2),
                             ('The upgrade ships in v2.1.3. Users must update.', 2),
                             ('Binance resumed withdrawals on Nov. 1. Deposits followed on Nov. 3.', 2),
                             ('Developers kept EIP-8037. The rollout is set for Dec. 15. Mainnet follows!', 3),
                             ('Trading volume hit $6.3B. Prices fell.', 2)):
            with self.subTest(value=value):
                parts = c.english_sentences(value)
                self.assertEqual(len(parts), count)
                self.assertEqual(' '.join(parts), value)

    def test_orphan_number_fragments_are_rejected(self):
        for source, copy_text in OLD_PARTS:
            with self.subTest(source=source):
                self.assertIn('source_sentence_fragment', c.segment_issues(source, copy_text))
                with self.assertRaises(ValueError):
                    auto.checked_copy(source, copy_text)
        with self.assertRaises(ValueError):
            checked_translation('1, when Binance restored Bitcoin withdrawals.', '1, 當時 Binance 恢復了 Bitcoin 提款。')
        # 千分位、句中數字照常。
        self.assertEqual(checked_translation('1,500 BTC moved to Binance', '1,500 BTC 轉入 Binance'), '1,500 BTC 轉入 Binance')
        self.assertEqual(c.segment_issues('Bitcoin fell 1%, then 2%', '比特幣先跌1%，再跌2%'), [])

    def test_abbreviated_month_may_become_a_chinese_numeric_date(self):
        self.assertEqual(auto.checked_copy(DEK, GOOD_DEK), GOOD_DEK)
        self.assertEqual(auto.checked_copy(DEK, GOOD_DEK.replace('11月1日', '十一月1日')),
                         GOOD_DEK.replace('11月1日', '十一月1日'))
        with self.assertRaises(ValueError):  # 原文沒有日期，譯文不能憑空多出11
            checked_translation('Binance restored Bitcoin withdrawals 1 week later', 'Binance 在11月1週後恢復 Bitcoin 提款')
        # 含年份的縮寫日期整句保留後，「2026年11月1日」要對得上，改成別天仍要擋。
        source = 'Binance restored Bitcoin withdrawals on Nov. 1, 2026, after the hack.'
        self.assertEqual(c.english_sentences(source), [source])
        good = 'Binance 在駭客事件後於2026年11月1日恢復 Bitcoin 提款。'
        self.assertEqual(checked_translation(source, good), good)
        with self.assertRaisesRegex(ValueError, 'date facts'):  # 數字相同但月日對調
            checked_translation(source, good.replace('11月1日', '1月11日'))

    def test_queued_split_card_is_redone_as_one_complete_point(self):
        now = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)
        row = {'id': 'binance-withdrawal-recovery', 'title': 'Binance completes withdrawal recovery four weeks after $6.3B hack',
               'title_zh': 'Binance 在遭駭客竊取 63億美元後四週完成提款服務恢復', 'summary': DEK,
               'summary_zh_points': [zh for _, zh in OLD_PARTS], 'source': 'Cointelegraph', 'official': False,
               'url': 'https://cointelegraph.com/news/binance-completes-withdrawal-recovery-four-weeks-after-63b-hack',
               'published': now - timedelta(hours=1), 'category': {'key': 'exchange'}, 'auto_copy_version': 2}
        c.stamp(row, [{'source': s, 'zh': zh} for s, zh in OLD_PARTS])
        self.assertIn('segment_translation_invalid', c.article_issues(row, now, required=False))
        replies = {row['title']: row['title_zh'], DEK: GOOD_DEK}
        env = {'CONTENT_PREFLIGHT_STRICT': '1', 'NEWS_AUTO_RECOVERY': '1', 'SLIM_NOTIFICATIONS': '1'}
        with patch.dict(os.environ, env), patch.object(news, 'translate_text', side_effect=lambda v: replies[v]):
            # 待發佇列裡的舊卡走正常的重新整理路徑：證據不過就重新斷句、重新翻譯。
            redone = news.add_translated_title(row, {}, now)
        self.assertEqual(redone['summary_zh_points'], [GOOD_DEK])
        self.assertEqual(redone['content_contract']['pairs'], [{'source': DEK, 'zh': GOOD_DEK}])


if __name__ == '__main__':
    unittest.main()
