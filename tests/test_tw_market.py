"""2026-12-17 DC 台美股重拆：收盤對帳單與台灣行事曆。

固定樣本取自 2026-12-17 凌晨實際讀到的證交所 OpenAPI 與美國財政部資料（12/15 收盤）。
"""
import json
import re
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import next_week_calendar
import slim_policy
import tw_market

TPE = ZoneInfo('Asia/Taipei')
MI = [{"日期": "1151215", "指數": "寶島股價指數", "收盤指數": "40000.00", "漲跌": "-", "漲跌點數": "1.00", "漲跌百分比": "-0.01", "特殊處理註記": ""},
      {"日期": "1151215", "指數": "發行量加權股價指數", "收盤指數": "36102.06", "漲跌": "-", "漲跌點數": "926.11", "漲跌百分比": "-2.50", "特殊處理註記": ""}]
FM = [{"Date": "1151214", "TradeVolume": "8860997316", "TradeValue": "639077314929", "Transaction": "3493267", "TAIEX": "37028.17", "Change": "213.78"},
      {"Date": "1151215", "TradeVolume": "9531846684", "TradeValue": "628025862366", "Transaction": "4457510", "TAIEX": "36102.06", "Change": "-926.11"}]
HOL = [{"Name": "中華民國開國紀念日", "Date": "1160101", "Weekday": "五", "Description": ""},
       {"Name": "國曆新年開始交易日", "Date": "1160104", "Weekday": "一", "Description": ""},
       {"Name": "市場無交易，僅辦理結算交割作業。", "Date": "1160202", "Weekday": "二", "Description": ""},
       {"Name": "農曆除夕及春節", "Date": "1160206", "Weekday": "六", "Description": ""},
       {"Name": "中秋節", "Date": "1160915", "Weekday": "三", "Description": ""}]


def treasury_xml(rows):
    entries = ''.join(
        '<entry><content type="application/xml"><m:properties>'
        f'<d:NEW_DATE m:type="Edm.DateTime">{d}T00:00:00</d:NEW_DATE>'
        f'<d:BC_10YEAR m:type="Edm.Double">{v}</d:BC_10YEAR></m:properties></content></entry>' for d, v in rows)
    return ('<feed xmlns="http://www.w3.org/2005/Atom" '
            'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" '
            'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">' + entries + '</feed>')


def fake_fetch(mi=MI, fm=FM, us=(('2026-12-11', 4.88), ('2026-12-14', 4.86), ('2026-12-15', 4.84)), hol=HOL, us_error=False):
    def fetch(url):
        if url == tw_market.MI_INDEX_URL:
            return json.dumps(mi, ensure_ascii=False)
        if url == tw_market.FMTQIK_URL:
            return json.dumps(fm, ensure_ascii=False)
        if url == tw_market.HOLIDAY_URL:
            return json.dumps(hol, ensure_ascii=False)
        if 'treasury.gov' in url:
            if us_error:
                raise OSError('treasury down')
            month = re.search(r'month=(\d{6})', url)[1]
            return treasury_xml([r for r in us if r[0].replace('-', '')[:6] == month])
        raise AssertionError(url)
    return fetch


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=TPE)


class CloseCardTests(unittest.TestCase):
    def run_check(self, now, state=None, **kw):
        state = {} if state is None else state
        sent, saves = [], []
        result = tw_market.check_close(state, now, sent.append, lambda: saves.append(json.dumps(state)), fake_fetch(**kw))
        return result, sent, state

    def test_real_sample_card(self):
        result, sent, state = self.run_check(at('2026-12-16T07:04'))
        self.assertEqual(result, 'sent')
        card = sent[0]
        self.assertEqual(card['title'], '【收盤對帳單】 🧾 12/15（二）')
        self.assertIn('**36,102.06**　▼926.11（-2.50%）', card['description'])
        self.assertIn('成交金額　**6,280.26 億元**', card['description'])
        self.assertIn('**4.84%**　較前一交易日 -0.02 個百分點', card['description'])
        self.assertIn('資料日期：台股 115/12/15｜美債 12/15（美東）', card['description'])
        self.assertIn('政府資料開放授權條款第1版', card['description'])
        self.assertEqual(state['tw_close']['last_date'], '2026-12-15')

    def test_pure_message_no_forbidden_items(self):
        _, sent, _ = self.run_check(at('2026-12-16T07:04'))
        text = json.dumps(sent[0], ensure_ascii=False)
        for word in ('三大法人', '外資', 'S&P', '那斯達克', '道瓊', '費半', 'VIX', 'http'):
            self.assertNotIn(word, text)

    def test_before_seven_not_due(self):
        self.assertEqual(self.run_check(at('2026-12-16T06:59'))[0], 'not_due')

    def test_no_resend_same_date(self):
        state = {'tw_close': {'last_date': '2026-12-15'}}
        result, sent, _ = self.run_check(at('2026-12-16T07:30'), state)
        self.assertEqual((result, sent), ('no_new_data', []))

    def test_late_marked_and_give_up(self):
        self.assertTrue(self.run_check(at('2026-12-16T09:10'))[1][0]['title'].startswith('補發｜'))
        result, sent, state = self.run_check(at('2026-12-16T13:31'))
        self.assertEqual((result, sent), ('gave_up', []))
        self.assertEqual(self.run_check(at('2026-12-16T14:00'), state)[0], 'not_due')

    def test_dates_must_match(self):
        # 對不上：不發、等下一輪（不丟例外，整輪 wm 不記失敗）
        with self.assertRaises(ValueError):
            tw_market.taiex_close(fake_fetch(fm=FM[:1]))
        result, sent, state = self.run_check(at('2026-12-16T07:04'), fm=FM[:1])
        self.assertEqual((result, sent), ('waiting:ValueError', []))
        self.assertNotIn('last_date', state['tw_close'])

    def test_close_must_match(self):
        bad = [dict(FM[1], TAIEX='36100.00')]
        self.assertEqual(self.run_check(at('2026-12-16T07:04'), fm=bad)[:2], ('waiting:ValueError', []))

    def test_source_down_waits_then_gives_up(self):
        def broken(url):
            raise OSError('twse down')
        state, sent = {}, []
        result = tw_market.check_close(state, at('2026-12-16T07:04'), sent.append, lambda: None, broken)
        self.assertEqual((result, sent), ('waiting:OSError', []))
        result = tw_market.check_close(state, at('2026-12-16T13:31'), sent.append, lambda: None, broken)
        self.assertEqual((result, sent), ('gave_up', []))
        self.assertTrue(state['tw_close']['done'])

    def test_weekend_not_sent_and_not_fetched(self):
        # 週五收盤週六清晨才出現：週六、週日都不查不發，週一早上發週五的卡
        fri_mi = [dict(MI[1], 日期='1151218')]
        fri_fm = [dict(FM[1], Date='1151218')]
        def no_fetch(url):
            raise AssertionError('weekend should not fetch')
        state, sent = {'tw_close': {'last_date': '2026-12-17'}}, []
        for day in ('2026-12-19T07:04', '2026-12-20T07:04'):
            self.assertEqual(tw_market.check_close(state, at(day), sent.append, lambda: None, no_fetch), 'not_trading_day')
        result, sent, state = self.run_check(at('2026-12-21T07:04'), state, mi=fri_mi, fm=fri_fm,
                                             us=(('2026-12-17', 4.80), ('2026-12-18', 4.82)))
        self.assertEqual(result, 'sent')
        self.assertEqual(sent[0]['title'], '【收盤對帳單】 🧾 12/18（五）')

    def test_weekday_holiday_not_sent_then_next_trading_day(self):
        # 2027/01/01（五）休市：當天不發、不再查；下個交易日 01/04（一）早上發 12/31 的卡
        dec31_mi = [dict(MI[1], 日期='1151231')]
        dec31_fm = [dict(FM[1], Date='1151231')]
        us = (('2026-12-30', 4.80), ('2026-12-31', 4.82))
        state = {'tw_close': {'last_date': '2026-12-30'}}
        result, sent, state = self.run_check(at('2027-01-01T07:04'), state, mi=dec31_mi, fm=dec31_fm, us=us)
        self.assertEqual((result, sent), ('not_trading_day', []))
        self.assertEqual(self.run_check(at('2027-01-01T08:00'), state, mi=dec31_mi, fm=dec31_fm, us=us)[0], 'not_due')
        result, sent, _ = self.run_check(at('2027-01-04T07:04'), state, mi=dec31_mi, fm=dec31_fm, us=us)
        self.assertEqual(result, 'sent')
        self.assertEqual(sent[0]['title'], '【收盤對帳單】 🧾 12/31（四）')

    def test_holiday_table_down_still_sends_on_weekday(self):
        def fetch(url):
            if url == tw_market.HOLIDAY_URL:
                raise OSError('holiday down')
            return fake_fetch()(url)
        state, sent = {}, []
        self.assertEqual(tw_market.check_close(state, at('2026-12-16T07:04'), sent.append, lambda: None, fetch), 'sent')

    def test_same_day_data_waits(self):
        self.assertEqual(self.run_check(at('2026-12-15T18:00'))[0], 'no_new_data')

    def test_stale_first_run_not_sent(self):
        self.assertEqual(self.run_check(at('2026-12-28T07:04'))[0], 'no_new_data')

    def test_treasury_missing_still_sends_taiwan(self):
        result, sent, _ = self.run_check(at('2026-12-16T07:04'), us_error=True)
        self.assertEqual(result, 'us_missing+sent')
        self.assertNotIn('美國', sent[0]['description'])
        self.assertNotIn('財政部', sent[0]['description'])

    def test_us_holiday_shows_its_own_date(self):
        _, sent, _ = self.run_check(at('2026-12-16T07:04'), us=(('2026-12-11', 4.88), ('2026-12-14', 4.86)))
        self.assertIn('美債 12/14（美東）', sent[0]['description'])


class TaiwanCalendarTests(unittest.TestCase):
    def events(self, now, manual=None, **kw):
        return tw_market.tw_events(now, days=10, fetch=fake_fetch(**kw),
                                   manual=manual or {'cbc': [], 'tsmc': [], 'settlement_overrides': {}})

    def test_holidays_weekdays_only(self):
        days = tw_market.holidays(fake_fetch())
        self.assertEqual([d.isoformat() for d, _ in days], ['2027-01-01', '2027-02-02', '2027-09-15'])

    def test_third_wednesday(self):
        self.assertEqual(tw_market.third_wednesday(2026, 12).isoformat(), '2026-12-16')
        self.assertEqual(tw_market.third_wednesday(2027, 1).isoformat(), '2027-01-20')

    def test_settlement_line_and_holiday_clash(self):
        events, _ = self.events(at('2026-12-14T07:00'))
        settle = [e for e in events if e['rule']['key'] == 'tw_settle']
        self.assertEqual(settle[0]['time'].astimezone(TPE).strftime('%m/%d %H:%M'), '12/16 13:30')
        clash, _ = self.events(at('2027-09-13T07:00'))
        row = next(e for e in clash if e['rule']['key'] == 'tw_settle')
        self.assertTrue(row['all_day'])
        self.assertIn('依期交所公告', row['rule']['name'])

    def test_manual_cbc(self):
        # 名稱由程式固定（管家靠這個名稱建活動），手動清單寫別的名稱也不會改到
        manual = {'cbc': [{'date': '2027-03-18', 'time': '16:00', 'name': '央行會議',
                           'source': 'https://www.cbc.gov.tw/'}],
                  'tsmc': [{'date': '2027-03-17', 'time': '14:00', 'source': 'https://investor.tsmc.com/'}],
                  'settlement_overrides': {}}
        events, _ = self.events(at('2027-03-15T07:00'), manual)
        names = {e['rule']['key']: e['rule']['name'] for e in events}
        self.assertEqual(names['tw_cbc'], '台灣央行理監事會決議')
        self.assertEqual(names['tw_tsmc'], '台積電法說會')

    def test_holiday_source_failure_reported(self):
        def broken(url):
            raise OSError('down')
        events, statuses = tw_market.tw_events(at('2026-12-14T07:00'), fetch=broken,
                                               manual={'cbc': [], 'tsmc': [], 'settlement_overrides': {}})
        self.assertFalse(statuses[0][1])
        self.assertTrue(any(e['rule']['key'] == 'tw_settle' for e in events))

    def test_today_card_lines_keep_status_bar_format(self):
        now = at('2027-09-15T07:04')
        events, _ = self.events(at('2027-09-13T07:00'))
        cards = slim_policy.calendar_cards(events, now)
        text = cards[0]['description']
        self.assertIn('**全天｜台股休市（中秋節）**', text)
        self.assertTrue(cards[0]['title'].startswith('🗓️ 今日總經行事曆｜09/15'))
        normal, _ = self.events(at('2026-12-14T07:00'))
        card = slim_policy.calendar_cards(normal, at('2026-12-16T07:04'))[0]
        self.assertRegex(card['description'], r'\*\*13:30｜台指期結算（12 月契約）\*\*（<t:\d+:R>）\n每月第三個星期三')

    def test_next_week_card_all_day_first(self):
        events, _ = self.events(at('2027-09-12T20:00'))
        card, _ = next_week_calendar.build_card(at('2027-09-12T20:05'), events)
        day = card['description'].split('**09/15（週三）**')[1]
        self.assertTrue(day.strip().startswith('全天｜台股休市（中秋節）'))


if __name__ == '__main__':
    unittest.main()
