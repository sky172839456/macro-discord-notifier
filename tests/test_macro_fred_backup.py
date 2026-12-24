"""2026-12-24 其他總經卡的 FRED 備援。全部用本機假資料，不連網、不發送。"""
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import claims_fred
import macro_fred as m
import notifier as n
from macro_result_integrity import details

KEY = "0123456789abcdef0123456789abcdef"  # 假金鑰
FAR = date(9999, 12, 31)
OLD = date(2026, 11, 20)
DAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)  # 紐約 10:30，三種公布時刻都過了 15 分鐘


def rule(key):
    return next(r for r in n.EVENT_RULES if r["key"] == key)


def series(values, first=(2025, 9), day=DAY, step=1):
    """依序給每期數值；最後一期在 day 首次出現，其餘早就有。"""
    rows = []
    for index, value in enumerate(values):
        year, month = m.shift(first, index * step)
        rows.append({"week": date(year, month, 1), "value": str(value), "end": FAR,
                     "start": day if index == len(values) - 1 else OLD})
    return rows


def ramp(*tail):
    """2025/09 起共 15 個月（到 2026/11），前面平的 100，尾端用指定數值。"""
    return [100.0] * (15 - len(tail)) + list(tail)


DATA = {
    "CPIAUCSL": series(ramp(100, 100.4, 100.3)), "CPIAUCNS": series(ramp(103, 103.5, 103.7)),
    "PPIFIS": series(ramp(100, 100.1, 100.0)), "PPIFID": series(ramp(105, 106.3, 105.7)),
    "PAYEMS": series(ramp(159000, 159144, 159138)), "UNRATE": series(ramp(4.2, 4.1, 4.0)),
    "JTSJOL": series(ramp(7190, 7525, 7739)[1:], first=(2025, 9)),
    "PCEPI": series(ramp(100, 100.3, 100.4)), "PCEPILFE": series(ramp(100, 100.3, 100.5)),
    "RSAFS": series(ramp(750000, 752250, 752250)), "DGORDER": series(ramp(300000, 300300, 295495)),
    "INDPRO": series(ramp(102, 101.6, 101.5)), "TCU": series(ramp(76.9, 76.4, 76.7)),
}
GDP = [
    {"week": date(2026, 4, 1), "value": "2.2", "start": date(2026, 9, 1), "end": FAR},
    {"week": date(2026, 7, 1), "value": "3.4", "start": date(2026, 10, 29), "end": date(2026, 11, 24)},
    {"week": date(2026, 7, 1), "value": "4.3", "start": date(2026, 11, 25), "end": FAR},
]
# 第三次估計的成長率沒變，FRED 不會多一個版本；要靠金額那條才看得出有公布。
GDP_LEVEL = [
    {"week": date(2026, 4, 1), "value": "24000", "start": date(2026, 9, 1), "end": FAR},
    {"week": date(2026, 7, 1), "value": "24200", "start": date(2026, 10, 29), "end": date(2026, 11, 24)},
    {"week": date(2026, 7, 1), "value": "24250", "start": date(2026, 11, 25), "end": date(2026, 12, 22)},
    {"week": date(2026, 7, 1), "value": "24251", "start": date(2026, 12, 23), "end": FAR},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.data = {**DATA, "A191RL1Q225SBEA": GDP, "GDPC1": GDP_LEVEL}
        self.asked = []
        for item in (patch.dict(os.environ, {"SLIM_NOTIFICATIONS": "1", "FRED_API_KEY": KEY}),
                     patch.object(claims_fred, "raw_rows", side_effect=self.read)):
            item.start()
            self.addCleanup(item.stop)

    def read(self, name, now, vintage_days, observed_days):
        self.asked.append(name)
        rows = self.data[name]
        if isinstance(rows, Exception):
            raise rows
        return rows

    def only(self, key):
        return patch.object(m, "SPECS", {key: m.SPECS[key]})

    def event(self, key, when=NOW - timedelta(hours=1)):
        return {"id": key, "time": when, "rule": rule(key)}

    def one(self, key, now=NOW, state=None, calendar=None):
        with self.only(key):
            items, errors = m.fetch(now, {} if state is None else state,
                                    [self.event(key, now - timedelta(hours=1))] if calendar is None else calendar, n.EVENT_RULES)
        self.assertEqual(errors, [])
        return items[0] if items else None


class MacroFredTests(Base):
    def test_every_card_has_period_current_and_previous(self):
        expected = {
            "cpi": ("2026/11｜前期 2026/10", "本次 **-0.1%**", "前值 0.4%", "本次 **3.7%**"),
            "ppi": ("2026/11｜前期 2026/10", "本次 **-0.1%**", "前值 0.1%", "本次 **5.7%**"),
            "jobs": ("2026/11｜前期 2026/10", "本次 **-0.6 萬人**", "前值 +14.4 萬人", "本次 **4.0%**", "前值 4.1%"),
            "jolts": ("本次 **773.9萬個**", "前值 752.5萬個"),
            "pce": ("2026/11｜前期 2026/10", "本次 **+0.1%**", "核心PCE月增率", "本次 **+0.2%**", "PCE年增率", "差 0.1"),
            "retail": ("零售銷售月增率（季調）", "本次 **+0.0%**", "前值 +0.3%"),
            "durable": ("未扣除價格變動", "本次 **-1.6%**", "前值 +0.1%"),
            "industrial": ("工業生產月增率（季調）", "本次 **-0.1%**", "前值 -0.4%", "產能利用率**　76.7%"),
        }
        for key, words in expected.items():
            with self.subTest(key=key):
                item = self.one(key)
                self.assertEqual(n.release_critical_missing(item), [])
                card = n.release_embed(item, None, None, NOW)
                for word in words:
                    self.assertIn(word, card["description"])
                source = [f["value"] for f in card["fields"] if f["name"] == "🔗 官方原始資料"]
                self.assertEqual(len(source), 1)
                self.assertIn("not endorsed or certified by the Federal Reserve Bank of St. Louis", source[0])
                self.assertLess(len(source[0]), 1024)
                self.assertNotIn(KEY, str(card))

    def test_gdp_third_estimate_with_unchanged_growth_is_still_a_release(self):
        text = details(self.one("gdp", datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)))[0]
        for word in ("2026年第3季（第三次估計）", "本次 **+4.3%**（2026年第3季）", "前值 +2.2%（2026年第2季）"):
            self.assertIn(word, text)

    def test_gdp_version_name_is_left_out_when_timing_does_not_match(self):
        self.data["GDPC1"] = GDP_LEVEL[:1] + GDP_LEVEL[3:]
        self.data["A191RL1Q225SBEA"] = GDP[:1] + [dict(GDP[2], start=date(2026, 12, 23))]
        text = details(self.one("gdp", datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)))[0]
        self.assertNotIn("估", text.split("\n")[0])

    def test_cpi_missing_year_ago_month_says_so(self):
        rows = series(ramp(103, 103.5, 103.7))
        rows[2]["value"] = "."  # 2025/11 官方沒有發布
        self.data["CPIAUCNS"] = rows
        self.assertIn("無法計算：官方去年同月指數未發布", details(self.one("cpi"))[0])

    def test_uses_release_day_version_not_later_revision(self):
        rows = series(ramp(300000, 300300, 295495))
        rows[-1]["end"] = DAY
        rows.append(dict(rows[-1], value="310000", start=DAY + timedelta(days=1), end=FAR))
        self.data["DGORDER"] = rows
        self.assertIn("本次 **-1.6%**", details(self.one("durable", NOW + timedelta(days=1)))[0])

    def test_waits_for_grace_window_and_every_series(self):
        self.assertIsNone(self.one("retail", datetime(2026, 12, 16, 13, 40, tzinfo=timezone.utc)))
        self.assertIsNone(self.one("retail", NOW + timedelta(days=2)))
        self.data["PCEPILFE"] = DATA["PCEPILFE"][:-1]
        self.assertIsNone(self.one("pce"))
        self.data["RSAFS"] = [dict(row, start=OLD) for row in DATA["RSAFS"]]  # 只有舊資料
        self.assertIsNone(self.one("retail"))

    def test_mismatched_period_or_missing_figure_is_an_error_not_a_card(self):
        for key, name, rows in (("retail", "RSAFS", series([1, 2], first=(2026, 5))),
                                ("durable", "DGORDER", DATA["DGORDER"][-1:])):
            with self.subTest(key=key), self.only(key):
                self.data[name] = rows
                items, errors = m.fetch(NOW, {}, [self.event(key)], n.EVENT_RULES)
                self.assertEqual(items, [])
                self.assertEqual(len(errors), 1)

    def test_errors_are_reported_without_stopping_other_items(self):
        self.data["CPIAUCSL"] = RuntimeError("CPIAUCSL HTTP 500")
        items, errors = m.fetch(NOW, {}, [], n.EVENT_RULES)
        self.assertEqual(errors, ["FRED cpi 備援：CPIAUCSL HTTP 500"])
        self.assertEqual({i["rule"]["key"] for i in items}, set(m.SPECS) - {"cpi", "gdp"})

    def test_when_it_connects(self):
        with patch.dict(os.environ, {"FRED_API_KEY": ""}):
            self.assertIsNone(self.one("retail"))
        self.assertIsNone(self.one("retail", state={"sent": {"release-event:retail:2026-12-16": "2026-12-16"}}))
        self.assertIsNone(self.one("retail", state={"sent": {"release-event:retail:2026-12-15": "2026-12-15"}}))
        self.assertEqual(self.asked, [])
        state = {}
        for minutes, expected in ((0, 1), (5, 1), (60, 2)):  # 行事曆沒列：約一小時一次
            self.one("retail", NOW + timedelta(minutes=minutes), state, [])
            self.assertEqual(len(self.asked), expected)
        self.one("retail", NOW + timedelta(minutes=65), state)  # 行事曆有列：每輪都查
        self.assertEqual(len(self.asked), 3)
        self.assertFalse(m.due("retail", datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc), {}, []))  # 週六


class MacroFredDeliveryTests(Base):
    """走正式的 run()，確認同一次公布只有一張卡。"""

    def setUp(self):
        super().setUp()
        from test_macro_calendar_delivery import MacroCalendarDeliveryTests
        self.fixture = MacroCalendarDeliveryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        os.environ["FRED_API_KEY"] = KEY
        self.fixture.now = NOW

    def primary(self, summary="", **extra):
        return {"id": "page-durable-x", "title": rule("durable")["name"], "rule": rule("durable"), "time_label": "官方公布時間",
                "url": "https://www.census.gov/other", "published": datetime(2026, 12, 16, 13, 30, tzinfo=timezone.utc),
                "summary": summary, **extra}

    GOOD = ("December 16, 2026 New orders for manufactured durable goods in November decreased $4.8 billion or 1.6 percent. "
            "November 2026 data are adjusted for seasonal variation. This followed a 0.1 percent October increase.")

    def cards(self, key="durable", now=NOW, releases=()):
        self.fixture.releases = list(releases)
        with self.only(key):
            n.run(now)
        return [c.args[1] for c in self.fixture.member_calls() if "最新數據" in c.args[1]["title"]]

    def test_primary_missing_uses_backup_once(self):
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(len(self.cards(now=NOW + timedelta(minutes=5))), 1)

    def test_primary_recovers_after_backup(self):
        self.cards()
        self.assertEqual(len(self.cards(now=NOW + timedelta(minutes=5), releases=[self.primary(self.GOOD)])), 1)

    def test_primary_recovers_after_late_backup_on_another_day(self):
        self.data["DGORDER"] = series(ramp(300000, 300300, 295495), day=DAY + timedelta(days=1))
        later = NOW + timedelta(days=1)
        self.assertEqual(len(self.cards(now=later)), 1)
        self.assertEqual(len(self.cards(now=later + timedelta(minutes=5), releases=[self.primary(self.GOOD)])), 1)

    def test_complete_primary_in_same_run_wins(self):
        for day in (DAY, DAY + timedelta(days=1)):
            with self.subTest(day=day):
                self.fixture.state.clear()
                self.fixture.send.reset_mock()
                self.data["DGORDER"] = series(ramp(300000, 300300, 295495), day=day)
                now = datetime(day.year, day.month, day.day, 15, 30, tzinfo=timezone.utc)
                cards = self.cards(now=now, releases=[self.primary(self.GOOD)])
                self.assertEqual(len(cards), 1)
                self.assertNotIn("FRED", str(cards[0]))

    def test_incomplete_primary_is_filled_by_backup(self):
        cards = self.cards(releases=[self.primary("unreadable")])
        self.assertEqual(len(cards), 1)
        self.assertIn("FRED", str(cards[0]))

    def test_bls_api_recovering_later_does_not_repeat_but_next_month_does(self):
        self.assertEqual(len(self.cards("jobs")), 1)
        def api(reference, now):
            return {"id": f"bls-api-jobs-{reference}-x", "title": rule("jobs")["name"], "rule": rule("jobs"), "summary": "",
                    "url": rule("jobs")["source"], "published": now, "reference_period": reference,
                    "jobs_metrics": {"payroll": -6000, "unemployment": 4.0}}
        later = NOW + timedelta(days=9)
        self.assertEqual(len(self.cards("jobs", later, [api("2026-M11", later)])), 1)
        self.assertEqual(len(self.cards("jobs", later, [api("2026-M12", later)])), 2)

    def test_no_key_changes_nothing(self):
        os.environ["FRED_API_KEY"] = ""
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.asked, [])

    def test_backup_error_reaches_admin_log_without_key(self):
        self.data["DGORDER"] = RuntimeError("DGORDER HTTP 400")
        self.assertEqual(self.cards(), [])
        log = str(self.fixture.admin_calls())
        self.assertIn("DGORDER HTTP 400", log)
        self.assertNotIn(KEY, log)


if __name__ == "__main__":
    unittest.main()
