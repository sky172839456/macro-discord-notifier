"""2026-12-22 初領失業金 FRED 備援。全部用本機假資料，不連網、不發送。"""
import io
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError

import claims_fred as cf
import notifier as n

KEY = "0123456789abcdef0123456789abcdef"  # 假金鑰
RULE = next(r for r in n.EVENT_RULES if r["key"] == "claims")
NOW = datetime(2026, 12, 17, 13, 34, tzinfo=timezone.utc)  # 台灣 12/17 21:34
FAR = "9999-12-31"


def row(day, value, start, end=FAR):
    return {"date": day, "value": value, "realtime_start": start, "realtime_end": end}


ICSA = [row("2026-12-05", "193000", "2026-12-10", "2026-12-16"), row("2026-12-05", "195000", "2026-12-17"),
        row("2026-12-12", "181000", "2026-12-17")]
IC4 = [row("2026-12-05", "189000", "2026-12-10"), row("2026-12-12", "187000", "2026-12-17")]


class FredBackupTests(unittest.TestCase):
    def setUp(self):
        self.data = {"ICSA": list(ICSA), "IC4WSA": list(IC4)}
        self.urls = []
        for item in (patch.dict(os.environ, {"SLIM_NOTIFICATIONS": "1", "FRED_API_KEY": KEY}),
                     patch.object(cf, "urlopen", side_effect=self.read)):
            item.start()
            self.addCleanup(item.stop)

    def read(self, request, timeout):
        self.urls.append(request.full_url)
        rows = self.data["IC4WSA" if "IC4WSA" in request.full_url else "ICSA"]
        if isinstance(rows, Exception):
            raise rows
        return io.BytesIO(json.dumps({"observations": rows}).encode())

    def fetch(self, now=NOW, state=None):
        return cf.fetch(now, state or {}, RULE)

    def test_card_has_same_figures_as_pdf_layout(self):
        item = self.fetch()
        self.assertEqual(item["published"], datetime(2026, 12, 17, 13, 30, tzinfo=timezone.utc))
        self.assertEqual(n.release_critical_missing(item), [])
        text = n.release_embed(item, item["published"], None, NOW)
        for expected in ("截至 2026/12/12（季調）", "本次 **181,000 人**", "前值 195,000 人",
                         "193,000 → 195,000 人", "四週移動平均**　187,000 人"):
            self.assertIn(expected, text["description"])
        source = next(f["value"] for f in text["fields"] if f["name"] == "🔗 官方原始資料")
        self.assertIn("not endorsed or certified by the Federal Reserve Bank of St. Louis", source)
        self.assertIn(cf.TERMS_URL, source)

    def test_unrevised_previous_has_no_revision_line(self):
        self.data["ICSA"] = [row("2026-12-05", "193000", "2026-12-10"), row("2026-12-12", "181000", "2026-12-17")]
        text = cf.details(self.fetch()["claims_data"])[0]
        self.assertNotIn("前值修正", text)
        self.assertIn("前值 193,000 人", text)

    def test_no_key_never_connects(self):
        with patch.dict(os.environ, {"FRED_API_KEY": ""}):
            self.assertIsNone(self.fetch())
        self.assertEqual(self.urls, [])

    def test_off_days_and_already_sent_never_connect(self):
        self.assertIsNone(self.fetch(NOW + timedelta(days=4)))  # 週一
        self.assertIsNone(self.fetch(state={"sent": {"release-event:claims:2026-12-17": "2026-12-17"}}))
        self.assertEqual(self.urls, [])

    def test_before_embargo_and_last_week_are_not_released(self):
        self.assertIsNone(self.fetch(NOW.replace(minute=29)))
        self.data["ICSA"] = ICSA[:1]  # 只有上週那筆
        self.assertIsNone(self.fetch())

    def test_holiday_wednesday_release(self):
        self.data["ICSA"] = [row("2026-12-12", "181000", "2026-12-17"), row("2026-12-19", "200000", "2026-12-23")]
        item = self.fetch(datetime(2026, 12, 23, 13, 40, tzinfo=timezone.utc))
        self.assertEqual(item["claims_data"]["current"], 200000)

    def test_wrong_period_or_missing_previous_is_blocked(self):
        for rows in ([row("2026-12-11", "181000", "2026-12-17")], [row("2026-12-12", "181000", "2026-12-17")]):
            with self.subTest(rows=rows):
                self.data["ICSA"] = rows
                with self.assertRaises(RuntimeError):
                    self.fetch()

    def test_average_failure_does_not_block_main_figure(self):
        self.data["IC4WSA"] = TimeoutError()
        text = cf.details(self.fetch()["claims_data"])[0]
        self.assertIn("181,000", text)
        self.assertNotIn("四週移動平均", text)

    def pages(self, pdf, now=NOW, state=None):
        with patch.object(n, "OFFICIAL_PAGE_RELEASES", []), patch.object(n, "fetch_claims_pdf_release", **pdf):
            return n.fetch_official_page_releases(now, state if state is not None else {})

    def test_pdf_failure_uses_backup_and_still_reports_pdf_error(self):
        state = {"official_pages": {"claims": "older"}}
        releases, ok, errors = self.pages({"side_effect": RuntimeError("blocked")}, state=state)
        self.assertEqual([r["id"] for r in releases], ["fred-claims-20261212"])
        self.assertIn("FRED 初領失業金備援", ok)
        self.assertEqual(len(errors), 1)
        self.assertEqual(state["official_pages"], {"claims": "older"})

    def test_pdf_stuck_on_last_week_uses_backup_and_pdf_result_skips_it(self):
        self.assertEqual(len(self.pages({"return_value": None})[0]), 1)
        self.urls.clear()
        self.assertEqual(self.pages({"return_value": {"id": "pdf"}})[0], [{"id": "pdf"}])
        self.assertEqual(self.urls, [])

    def test_errors_never_contain_the_key(self):
        self.data["ICSA"] = HTTPError(f"https://x.invalid/?api_key={KEY}", 400, KEY, {}, None)
        _, _, errors = self.pages({"side_effect": RuntimeError("blocked")})
        self.assertIn("ICSA HTTP 400", errors[-1])
        self.assertNotIn(KEY, " ".join(errors))

    def test_missing_key_is_named_in_health_error(self):
        with patch.dict(os.environ, {"FRED_API_KEY": ""}):
            _, _, errors = self.pages({"side_effect": RuntimeError("blocked")})
        self.assertIn("FRED 備援金鑰未設定", errors[0])

    def test_backup_then_recovered_pdf_sends_one_card(self):
        from test_macro_calendar_delivery import MacroCalendarDeliveryTests
        item = self.fetch()
        run = MacroCalendarDeliveryTests()
        run.setUp()
        self.addCleanup(run.doCleanups)
        run.now, run.releases = NOW, [item]
        n.run(NOW)
        self.assertEqual(len(run.member_calls()), 1)
        summary = ("In the week ending December 12, the advance figure for seasonally adjusted initial claims was "
                   "181,000, a decrease of 14,000 from the previous week's revised level.")
        run.releases = [{"id": "pdf-claims-20261217-x", "summary": summary, "rule": RULE, "title": RULE["name"],
                         "url": "https://oui.doleta.gov/press/2026/121726.pdf", "time_label": "官方公布時間",
                         "published": datetime(2026, 12, 17, 13, 30, tzinfo=timezone.utc)}]
        n.run(NOW + timedelta(minutes=5))
        self.assertEqual(len(run.member_calls()), 1)


if __name__ == "__main__":
    unittest.main()
