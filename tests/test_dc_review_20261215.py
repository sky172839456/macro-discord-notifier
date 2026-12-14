"""2026-12-15 總整理 DC 只讀檢查發現的三種卡面錯誤（停擺另在本機補位程式修）。

1. 12/10 初領卡前值寫成 1,712,000：把後段「連續申請人數」的前值修正當成初領前值。
2. 12/10 CPI 卡沒有官方時間、沒標補發：BLS 行事曆 403、快照過期，備援行事曆又認不得「CPI m/m」。
3. 12/14 幣圈「泰國盤谷銀行 (KBank)」：KBank 兩個大寫開頭，沒進專名核對。
4. 12/14 全球 Nvidia：「Nvidia cutting … could reset」的假設被寫成「Nvidia 將…下調」。
"""
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import macro_result_integrity as integrity
import news_auto_recovery as auto
import notifier as n
from notification_quality import checked_translation, time_copy

CLAIMS_1210 = (Path(__file__).parent / "fixtures" / "claims_20261210_insured_revision.txt").read_text(encoding="utf-8")
CLAIMS_1022 = (Path(__file__).parent / "fixtures" / "claims_20261022_wrapped.txt").read_text(encoding="utf-8")


class ClaimsPreviousValueTests(unittest.TestCase):
    def item(self, text=CLAIMS_1210, url="https://oui.doleta.gov/press/2026/121026.pdf",
             published=datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc)):
        return {"summary": text, "url": url, "published": published, "rule": {"key": "claims"}}

    def test_insured_unemployment_revision_is_not_initial_claims_previous(self):
        numbers, missing = integrity.claims(self.item())
        self.assertEqual(missing, [])
        self.assertIn("本次 **193,000 人**", numbers)
        self.assertIn("前值 181,000 人", numbers)
        self.assertIn("12,000", numbers)
        self.assertIn("四週移動平均**　191,750 人", numbers)
        for wrong in ("1,712,000", "1,730,000", "1,519,000", "前值修正", "1,712,750"):
            self.assertNotIn(wrong, numbers)

    def test_initial_claims_revision_in_its_own_paragraph_is_kept(self):
        numbers, missing = integrity.claims(self.item(
            CLAIMS_1022, "https://oui.doleta.gov/press/2026/102226.pdf",
            datetime(2026, 10, 22, 12, 30, tzinfo=timezone.utc)))
        self.assertEqual(missing, [])
        self.assertIn("前值修正**　199,000 → 200,000 人", numbers)
        self.assertIn("四週移動平均**　197,750 人", numbers)

    def test_legacy_formatter_reads_the_same_paragraph(self):
        text = n.format_metrics(CLAIMS_1210, "claims")
        self.assertIn("193,000", text)
        self.assertIn("181,000", text)
        self.assertNotIn("1,730,000", text)
        self.assertNotIn("1,712,000", text)


class DailyCalendarCpiPpiTests(unittest.TestCase):
    PAYLOAD = [
        {"country": "USD", "title": "CPI m/m", "date": "2026-12-10T08:30:00-05:00"},
        {"country": "USD", "title": "Core CPI m/m", "date": "2026-12-10T08:30:00-05:00"},
        {"country": "USD", "title": "PPI m/m", "date": "2026-12-15T08:30:00-05:00"},
        {"country": "USD", "title": "Unemployment Claims", "date": "2026-12-10T08:30:00-05:00"},
        {"country": "EUR", "title": "CPI y/y", "date": "2026-12-10T05:00:00-05:00"},
    ]

    def events(self):
        with patch.object(n, "http_json_get", return_value=self.PAYLOAD):
            events, ok = n.fetch_public_calendar()
        self.assertTrue(ok)
        return n.merge_calendar_events(events)

    def test_backup_calendar_keeps_cpi_and_ppi(self):
        keys = {(e["rule"]["key"], e["time"].isoformat()) for e in self.events()}
        self.assertIn(("cpi", "2026-12-10T13:30:00+00:00"), keys)
        self.assertIn(("ppi", "2026-12-15T13:30:00+00:00"), keys)
        self.assertIn(("claims", "2026-12-10T13:30:00+00:00"), keys)
        # 同時間的 CPI m/m 與 Core CPI m/m 只算一個事件；歐元區 CPI 不收。
        self.assertEqual(sum(1 for e in self.events() if e["rule"]["key"] == "cpi"), 1)

    def test_late_cpi_now_gets_official_time_and_late_label(self):
        detected = datetime(2026, 12, 11, 0, 34, tzinfo=timezone.utc)
        item = {"rule": {"key": "cpi"}}
        official, _ = n.release_schedule_times(item, self.events(), detected)
        self.assertEqual(official, datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc))
        timing, late = time_copy(official, detected, scheduled=True)
        self.assertTrue(late)
        self.assertIn("官方排定時間：2026/12/10 21:30", timing)
        self.assertIn("補發", timing)


class NameGlossTests(unittest.TestCase):
    SOURCE = ("SBI and KBank will explore yen- and won-denominated stablecoins for cross-border "
              "payments between Asia's two largest economies.")

    def test_two_capital_name_with_made_up_chinese_name_is_rejected(self):
        bad = "SBI 與泰國盤谷銀行 (KBank) 將探索以日圓與韓元計價的穩定幣，用於亞洲兩大經濟體之間的跨境支付。"
        with self.assertRaisesRegex(ValueError, "unverified Chinese name"):
            checked_translation(self.SOURCE, bad)

    def test_name_kept_in_english_passes(self):
        good = "SBI 與 KBank 將探索以日圓與韓元計價的穩定幣，用於亞洲兩大經濟體之間的跨境支付。"
        self.assertIn("KBank", checked_translation(self.SOURCE, good))

    def test_verified_and_all_caps_glosses_unchanged(self):
        self.assertIn("輝達 (Nvidia)", checked_translation("Nvidia shares rose.", "輝達 (Nvidia) 股價上漲。"))
        self.assertIn("(SEC)", checked_translation("The SEC sued the firm.", "美國證券交易委員會 (SEC) 起訴了該公司。"))


class HypotheticalActionTests(unittest.TestCase):
    SOURCE = ("Nvidia cutting its forecast for 2027 revenue growth from 75% to between 55% and 60% "
              "could reset investor expectations and help the chip stocks find a bottom.")

    def setUp(self):
        env = patch.dict(os.environ, {"SLIM_NOTIFICATIONS": "1"}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def test_hypothetical_cut_written_as_fact_is_rejected(self):
        bad = "Nvidia 將 2027 年營收成長預測從 75% 下調至 55% 至 60% 之間，這可能會重塑投資者的預期，並有助於晶片類股觸底。"
        with self.assertRaisesRegex(ValueError, "hypothetical"):
            auto.checked_copy(self.SOURCE, bad)

    def test_conditional_translation_passes(self):
        good = "若 Nvidia 將 2027 年營收成長預測從 75% 下調至 55% 至 60% 之間，可能會重塑投資者的預期，並有助於晶片類股觸底。"
        self.assertTrue(auto.checked_copy(self.SOURCE, good).startswith("若"))

    def test_ordinary_sentences_are_not_caught(self):
        self.assertFalse(auto.hypothetical_as_fact(
            "Nvidia cut its forecast and could see more pressure.", "Nvidia 已下調預測，可能面臨更多壓力。"))
        self.assertFalse(auto.hypothetical_as_fact(
            "Fed cutting rates could boost bitcoin.", "聯準會降息可能提振比特幣。"))
        self.assertFalse(auto.hypothetical_as_fact(
            "Bitcoin mining difficulty could rise this week.", "比特幣挖礦難度本週將可能上升。"))


if __name__ == "__main__":
    unittest.main()
