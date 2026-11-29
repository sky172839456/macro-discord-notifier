"""2026-11-29：交易所提款恢復（withdrawal recovery）不是追回資金，也不是撤回。

英文原文取自 Cointelegraph「Binance completes withdrawal recovery four weeks after $6.3B hack」
（2026-11-26）；錯誤譯文是實際送出的卡片與同篇各句的機器翻譯。
"""
import unittest

from content_contract import article_issues, stamp
from news_auto_recovery import checked_copy
from news_copy_terms import semantic_repairs, withdrawal_meaning
from notification_quality import checked_translation

TITLE = 'Binance completes withdrawal recovery four weeks after $6.3B hack'
BAD_TITLE = 'Binance 在遭駭客竊取 63億美元後四週完成提領款項的追回'
FIXED_TITLE = 'Binance 在遭駭客竊取 63億美元後四週完成提款服務恢復'
DEK = ('The announcement concludes a phased withdrawal recovery that began on Nov. 1, when Binance restored '
       'Bitcoin withdrawals following the record crypto theft.')
BAD_DEK = '這項公告結束了自11月1日開始的分階段撤回恢復，當時 Binance 在創紀錄的加密資產盜竊事件後恢復了 Bitcoin 提領。'
LIFTED = ('Binance said Thursday it had lifted all withdrawal suspensions related to its October hack, four weeks after '
          'an attack drained $6.3 billion in funds from the exchange in the largest cryptocurrency theft on record.')
BAD_LIFTED = ('Binance 週四表示，已解除與十月駭客攻擊相關的所有撤回暫停，距離攻擊從交易所竊取 63億美元資金已過四週，'
              '這是有紀錄以來最大的加密資產盜竊案。')
PHISHING = ('Binance warned users against phishing attempts, saying it would never request passwords or seed phrases '
            'or offer expedited withdrawals.')
BAD_PHISHING = 'Binance 警告用戶防範網路釣魚，表示絕不會索取密碼或助記詞，也不會提供加速撤回。'
PHASED = ('Thursday’s announcement marks the end of a phased recovery process that began on Nov. 1, when Binance resumed '
          'Bitcoin (BTC) withdrawals before gradually restoring services across other blockchain networks.')
BAD_PHASED = ('週四的公告標誌著自11月1日開始的分階段追回程序結束，當時 Binance 恢復了 Bitcoin（BTC）提款，'
              '之後逐步恢復其他區塊鏈網路的服務。')
REMAIN = ('USDC withdrawals, for instance, remain suspended on Hedera and World Chain due to low hot wallet balances '
          'and on Sonic due to security issues.')
BAD_REMAIN = '例如，由於熱錢包餘額不足，USDC 撤回在 Hedera 和 World Chain 上仍然暫停，Sonic 則因安全問題暫停。'
NEARLY = ('In an announcement, Binance said withdrawals had resumed across nearly all networks, with a small number '
          'remaining temporarily suspended due to maintenance or planned upgrades unrelated to the hack.')
GOOD_NEARLY = 'Binance 在公告中表示，幾乎所有網路的提款均已恢復，少數網路因維護或與駭客事件無關的計劃升級而暫時暫停。'


class WithdrawalRecoveryTests(unittest.TestCase):
    def test_real_title_is_service_restored_not_funds_clawed_back(self):
        self.assertEqual(withdrawal_meaning(TITLE, BAD_TITLE), FIXED_TITLE)
        self.assertEqual(checked_translation(TITLE, BAD_TITLE), FIXED_TITLE)
        self.assertEqual(checked_copy(TITLE, BAD_TITLE), FIXED_TITLE)
        self.assertEqual(withdrawal_meaning(TITLE, FIXED_TITLE), FIXED_TITLE)

    def test_real_summary_and_body_sentences(self):
        fixed = checked_copy(DEK, BAD_DEK)
        self.assertIn('分階段提款恢復', fixed)
        self.assertNotIn('撤回', fixed)
        self.assertIn('所有提款暫停', checked_copy(LIFTED, BAD_LIFTED))
        self.assertIn('加速提款', checked_copy(PHISHING, BAD_PHISHING))
        fixed = checked_copy(PHASED, BAD_PHASED)
        self.assertIn('分階段恢復程序', fixed)
        self.assertNotIn('追回', fixed)
        for source, bad in ((DEK, BAD_DEK), (LIFTED, BAD_LIFTED), (PHISHING, BAD_PHISHING), (PHASED, BAD_PHASED)):
            once = semantic_repairs(source, bad)
            self.assertEqual(semantic_repairs(source, once), once)

    def test_withdrawals_that_remain_suspended_stay_suspended(self):
        fixed = checked_copy(REMAIN, BAD_REMAIN)
        self.assertIn('USDC 提款在 Hedera 和 World Chain 上仍然暫停', fixed)
        with self.assertRaises(ValueError):
            checked_copy(REMAIN, '例如，USDC 提款已在 Hedera 和 World Chain 上恢復，Sonic 也已恢復。')
        self.assertEqual(checked_copy(NEARLY, GOOD_NEARLY), GOOD_NEARLY)
        with self.assertRaises(ValueError):  # nearly all 不能寫成全部恢復
            checked_copy(NEARLY, GOOD_NEARLY.replace('幾乎所有網路', '所有網路'))

    def test_genuine_recovered_funds_keep_recovery(self):
        source = 'Binance kept withdrawals open as investigators recovered $120 million of the stolen funds.'
        copy_text = '在調查人員追回1.2億美元失竊資金之際，Binance 維持提款開放。'
        self.assertEqual(withdrawal_meaning(source, copy_text), copy_text)
        self.assertEqual(withdrawal_meaning('Investigators recover stolen funds from the Binance hack',
                                            '調查人員追回幣安駭客事件的失竊資金'), '調查人員追回幣安駭客事件的失竊資金')

    def test_mixed_restored_withdrawals_and_recovered_funds_keep_both(self):
        source = 'Binance restored withdrawals as authorities recovered $120 million of the stolen funds.'
        good = 'Binance 恢復提款，當局追回了1.2億美元的失竊資金。'
        self.assertEqual(withdrawal_meaning(source, good), good)
        self.assertEqual(semantic_repairs(source, good), good)
        for bad in ('Binance 追回提款，當局恢復了1.2億美元的失竊資金。',
                    'Binance 撤回提款，當局追回了1.2億美元的失竊資金。',
                    'Binance 提款，當局追回了1.2億美元的失竊資金。'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    withdrawal_meaning(source, bad)

    def test_real_retractions_and_other_withdrawals_untouched(self):
        source = 'The regulator withdrew its claims against the exchange, while Binance withdrawals stayed open.'
        copy_text = '監管機關撤回對該交易所的法律請求，Binance 的提款則維持開放。'
        self.assertEqual(withdrawal_meaning(source, copy_text), copy_text)
        with self.assertRaises(ValueError):  # 兩個撤回分不出哪個是提款
            withdrawal_meaning(source, '監管機關撤回對該交易所的法律請求，Binance 的撤回則維持開放。')
        for source, copy_text in (('Bitcoin ETF withdrawals continued for a third week', 'Bitcoin ETF 撤回連續第三週'),
                                  # 每個 withdrawal 都已譯成提款時，撤回是另一件事（這裡是撤下上架）。
                                  ('Coinbase pulls the token listing as withdrawals spike', 'Coinbase 撤回該代幣上架，提款激增'),
                                  ('Russia completes troop withdrawal from the border', '俄羅斯完成從邊境撤回部隊'),
                                  ('Users can cancel pending withdrawals on the exchange', '用戶可在交易所撤回待處理的提款')):
            with self.subTest(source=source):
                self.assertEqual(withdrawal_meaning(source, copy_text), copy_text)
        with self.assertRaises(ValueError):  # 原文沒有取消／撤回，譯文卻寫撤回提款
            withdrawal_meaning('Binance resumed Bitcoin withdrawals', 'Binance 撤回了 Bitcoin 提款')

    def test_queued_copy_with_clawback_wording_is_retranslated_not_sent(self):
        row = stamp({'title': TITLE, 'title_zh': BAD_TITLE, 'summary': LIFTED, 'summary_zh_points': [BAD_LIFTED],
                     'url': 'https://cointelegraph.com/x'}, [{'source': LIFTED, 'zh': BAD_LIFTED}])
        issues = article_issues(row, required=False)
        self.assertIn('title_translation_stale', issues)
        self.assertIn('segment_translation_stale', issues)


if __name__ == '__main__':
    unittest.main()
