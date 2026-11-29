"""2026-11-29：Ethereum 的 gas 是手續費單位，不是天然氣；真正的能源新聞照舊。

英文原文取自 Cointelegraph「Ethereum devs set Glamsterdam's Hoodi rollout for mid-December after delays」
（2026-11-27），錯誤譯文是實際送出的卡片。
"""
import unittest

from content_contract import article_issues, stamp
from news_auto_recovery import checked_copy
from news_copy_terms import gas_meaning, semantic_repairs

DEK = ("Glamsterdam’s Hoodi upgrade was delayed in October after concerns that changes to gas pricing "
       "could break some existing smart contracts.")
BAD_DEK = '由於擔心對天然氣價格的變更可能會破壞一些現有的智能合約，Glamsterdam 的 Hoodi 升級在十月被延遲。'
FIXED_DEK = '由於擔心對 Gas 費用定價的變更可能會破壞一些現有的智能合約，Glamsterdam 的 Hoodi 升級在十月被延遲。'
RUN_OUT = ('However, testing found that under the new rules, some smart contracts could run out of gas and fail, '
           'prompting developers to delay the Hoodi rollout originally set for Oct. 26.')
BAD_RUN_OUT = '然而，測試發現在新規則下，一些智能合約可能會耗盡天然氣並失敗，促使開發人員推遲原定於 10 月 26 日的 Hoodi 推出。'
PROPOSAL = ('Execution-layer teams reached broad agreement to keep EIP-8037 as written after some developers warned '
            'that revising the gas pricing proposal could break other smart contracts and further delay the mainnet rollout.')
BAD_PROPOSAL = ('執行層團隊達成廣泛共識，維持 EIP-8037 原樣，此前一些開發人員警告，修改天然氣定價提案可能會破壞其他智能合約，'
                '並進一步推遲主網推出。')


class GasMeaningTests(unittest.TestCase):
    def test_real_glamsterdam_summary_becomes_gas_fees(self):
        self.assertEqual(gas_meaning(DEK, BAD_DEK), FIXED_DEK)
        self.assertEqual(checked_copy(DEK, BAD_DEK), FIXED_DEK)
        self.assertEqual(gas_meaning(DEK, FIXED_DEK), FIXED_DEK)

    def test_other_article_sentences_with_gas(self):
        fixed = checked_copy(RUN_OUT, BAD_RUN_OUT)
        self.assertNotIn('天然氣', fixed)
        self.assertIn('Gas 不足', fixed)
        fixed = checked_copy(PROPOSAL, BAD_PROPOSAL)
        self.assertIn('修改 Gas 費用定價提案', fixed)
        self.assertIn('EIP-8037', fixed)
        for source, bad in ((RUN_OUT, BAD_RUN_OUT), (PROPOSAL, BAD_PROPOSAL)):
            once = gas_meaning(source, bad)
            self.assertEqual(gas_meaning(source, once), once)

    def test_gas_fee_wording_variants(self):
        source = 'Ethereum gas fees fell to 0.3 gwei as blob usage on layer-2 rollups rose'
        self.assertEqual(gas_meaning(source, 'Ethereum 天然氣費用跌至 0.3 gwei'), 'Ethereum Gas 費用跌至 0.3 gwei')
        self.assertEqual(gas_meaning('Validators vote to raise the Ethereum gas limit to 60 million',
                                     '驗證者投票將 Ethereum 天然氣上限提高至6000萬'),
                         '驗證者投票將 Ethereum Gas 上限提高至6000萬')

    def test_real_energy_news_keeps_natural_gas(self):
        for source, copy_text in (
                ('Natural gas prices jumped 8% at Henry Hub as a cold snap lifted heating demand',
                 '寒流推升暖氣需求，Henry Hub 天然氣價格上漲8%'),
                ('US gas exports hit a record as LNG demand surges in Europe', '歐洲液化天然氣需求激增，美國天然氣出口創新高'),
                ('Gas prices climb ahead of Thanksgiving travel', '感恩節出行前天然氣價格攀升'),
                ('Bitcoin miners sign deals for stranded natural gas as blockchain fees fall',
                 '區塊鏈手續費下滑，比特幣礦工簽約使用閒置天然氣'),
                ('Oil and gas stocks rally while Ethereum slips', '油氣股上漲，Ethereum 下跌，天然氣類股同步走高')):
            with self.subTest(source=source):
                self.assertEqual(gas_meaning(source, copy_text), copy_text)
                self.assertEqual(semantic_repairs(source, copy_text), copy_text)

    def test_token_and_company_names_stay_names(self):
        self.assertEqual(gas_meaning('NEO and GAS rally as Neo blockchain upgrade goes live',
                                     'NEO 和天然氣在 Neo 區塊鏈升級上線後上漲'),
                         'NEO 和 GAS 在 Neo 區塊鏈升級上線後上漲')
        kept = 'NEO 的 GAS 代幣在區塊鏈升級後上漲'
        self.assertEqual(gas_meaning('NEO’s GAS token rises after the blockchain upgrade', kept), kept)
        kept = 'Gas Network 與 Ethereum 驗證者合作'
        self.assertEqual(gas_meaning('Gas Network partners with Ethereum validators', kept), kept)
        with self.assertRaises(ValueError):
            gas_meaning('Gas Network partners with Ethereum validators', '天然氣網路與 Ethereum 驗證者合作')

    def test_mixed_energy_and_blockchain_gas_is_rejected(self):
        for source, copy_text in (
                ('Ethereum gas fees drop as natural gas prices surge in Europe', 'Ethereum 天然氣費用下降，歐洲天然氣價格飆升'),
                ('LNG shipper tokenizes cargo on Ethereum, gas costs for smart contracts fall',
                 '液化天然氣航運商在 Ethereum 上代幣化貨物，智能合約的天然氣成本下降')):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    gas_meaning(source, copy_text)
        # 漲勢 runs out of gas 是後繼乏力，不是 Gas 不足，也不是天然氣。
        for source in ('Ether rally runs out of gas below $4,000', 'Bitcoin rally runs out of gas as traders lock in gains'):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    gas_meaning(source, '漲勢耗盡天然氣')

    def test_queued_copy_with_natural_gas_is_retranslated_not_sent(self):
        row = stamp({'title': 'Ethereum devs set Glamsterdam’s Hoodi rollout for mid-December after delays',
                     'title_zh': 'Ethereum 開發者在延誤後將 Glamsterdam 的 Hoodi 推出時間定在十二月中旬',
                     'summary': DEK, 'summary_zh_points': [BAD_DEK], 'url': 'https://cointelegraph.com/x'},
                    [{'source': DEK, 'zh': BAD_DEK}])
        self.assertIn('segment_translation_stale', article_issues(row, required=False))
        fixed = dict(row, summary_zh_points=[FIXED_DEK])
        stamp(fixed, [{'source': DEK, 'zh': FIXED_DEK}])
        self.assertNotIn('segment_translation_stale', article_issues(fixed, required=False))


if __name__ == '__main__':
    unittest.main()
