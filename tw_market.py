"""台美股：收盤對帳單與台灣行事曆（2026-12-17 本人選「全部照建議」，DC 台美股重拆）。

收盤對帳單（🧾｜收盤對帳單）
- 每個台股交易日早上 07:00 後，發「前一個交易日」的台股收盤（加權指數、成交金額）
  ＋美國 10 年期公債殖利率；一天最多一則。
- 證交所 OpenAPI 是隔天清晨才更新（12/15 的資料 12/16 05:21 出現），所以早上發。
- MI_INDEX 與 FMTQIK 要同一個日期、收盤指數一致，而且是還沒發過的日期才發；
  休市沒有新資料就不發。09:00 後才湊齊標「補發」；13:30 後當天不再發。
- 只放數字、時間、來源（R44 推播卡純訊息）。不放三大法人（證交所網站端點，
  使用條款第 6 條禁自動下載）、美股指數點位（版權）、VIX、ETF 價格（授權未查清）。

台灣行事曆（併進 🏦 今日／下週行事曆，標題與行格式不改）
- 台股休市：證交所 OpenAPI holidaySchedule，只列週一到週五。
- 台指期結算：每月第三個星期三 13:30；撞休市就看手動清單，沒有就寫「依期交所公告」。
- 央行理監事會、台積電法說會：手動清單 tw_calendar_manual.json（官方公布後更新）。
"""
from __future__ import annotations

import json
import ssl
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo('Asia/Taipei')
WEEKDAYS = '一二三四五六日'
UA = 'WV-macro-discord-notifier/tw-close (+https://www.wviewture.com)'

MI_INDEX_URL = 'https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX'
FMTQIK_URL = 'https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK'
HOLIDAY_URL = 'https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule'
HOLIDAY_PAGE = 'https://www.twse.com.tw/zh/trading/holiday.html'
TAIFEX_PAGE = 'https://www.taifex.com.tw/cht/4/calendar'
TREASURY_URL = ('https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'
                '?data=daily_treasury_yield_curve&field_tdr_date_value_month={month}')
MANUAL_FILE = Path(__file__).with_name('tw_calendar_manual.json')

TAIEX_NAME = '發行量加權股價指數'
SEND_FROM = time(7, 0)
LATE_AFTER = time(9, 0)
GIVE_UP_AFTER = time(13, 30)
STATE_KEY = 'tw_close'

# 行事曆事件的 rule key；只用在 🏦 行事曆卡，不進結果卡與日報。
TW_KEYS = {'tw_holiday', 'tw_settle', 'tw_cbc', 'tw_tsmc'}
CBC_NAME = '台灣央行理監事會決議'
TSMC_NAME = '台積電法說會'


def _context() -> ssl.SSLContext:
    # 證交所憑證少了 Subject Key Identifier，Python 3.13 起預設的嚴格模式會拒絕。
    # 只關掉嚴格模式那一項，照樣驗證憑證鏈與主機名（Actions 目前跑 3.12，不受影響）。
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, 'VERIFY_X509_STRICT', 0)
    return ctx


def http_text(url: str) -> str:
    with urlopen(Request(url, headers={'User-Agent': UA, 'Accept': 'application/json, application/xml'}),
                 timeout=30, context=_context()) as response:
        return response.read().decode('utf-8')


def roc_date(value: str) -> date:
    value = str(value).strip()
    return date(int(value[:-4]) + 1911, int(value[-4:-2]), int(value[-2:]))


def number(value: Any) -> float:
    return float(str(value).replace(',', '').strip())


# ---------- 收盤對帳單 ----------

def taiex_close(fetch: Callable[[str], str] = http_text) -> dict[str, Any]:
    """加權指數＋成交金額；兩個端點日期一致、收盤一致才回傳，否則丟 ValueError。"""
    rows = json.loads(fetch(MI_INDEX_URL))
    row = next((r for r in rows if str(r.get('指數', '')).strip() == TAIEX_NAME), None)
    if row is None:
        raise ValueError('MI_INDEX 沒有加權指數')
    day = roc_date(row['日期'])
    turnover = next((r for r in json.loads(fetch(FMTQIK_URL)) if roc_date(r['Date']) == day), None)
    if turnover is None:
        raise ValueError(f'FMTQIK 還沒有 {day}')
    close = number(row['收盤指數'])
    if abs(close - number(turnover['TAIEX'])) > 0.005:
        raise ValueError('MI_INDEX 與 FMTQIK 收盤指數不一致')
    sign = {'+': 1, '-': -1}.get(str(row.get('漲跌', '')).strip(), 0)
    change = sign * number(row['漲跌點數']) if sign else 0.0
    if sign and abs(abs(change) - abs(number(turnover['Change']))) > 0.005:
        raise ValueError('MI_INDEX 與 FMTQIK 漲跌點數不一致')
    return {'date': day, 'close': close, 'change': change,
            'percent': sign * abs(number(row['漲跌百分比'])) if sign else 0.0,
            'value': number(turnover['TradeValue'])}


def treasury_10y(day: date, fetch: Callable[[str], str] = http_text) -> list[tuple[str, float]]:
    """財政部每日殖利率（10 年期），回傳 [(YYYY-MM-DD, 殖利率)]，含上個月以便算差。"""
    months = {day.strftime('%Y%m'), (day.replace(day=1) - timedelta(days=1)).strftime('%Y%m')}
    ns = {'m': 'http://schemas.microsoft.com/ado/2007/08/dataservices/metadata',
          'd': 'http://schemas.microsoft.com/ado/2007/08/dataservices'}
    rows = {}
    for month in sorted(months):
        root = ET.fromstring(fetch(TREASURY_URL.format(month=month)))
        for props in root.iter('{%s}properties' % ns['m']):
            when, value = props.find('d:NEW_DATE', ns), props.find('d:BC_10YEAR', ns)
            if when is not None and value is not None and (value.text or '').strip():
                rows[when.text[:10]] = float(value.text)
    return sorted(rows.items())


def build_close_card(tw: dict[str, Any], us_rows: list[tuple[str, float]], now: datetime) -> dict[str, Any]:
    day = tw['date']
    arrow = '▲' if tw['change'] > 0 else '▼' if tw['change'] < 0 else '－'
    lines = ['### 台股｜加權指數',
             f"**{tw['close']:,.2f}**　{arrow}{abs(tw['change']):,.2f}（{tw['percent']:+.2f}%）",
             f"成交金額　**{tw['value'] / 1e8:,.2f} 億元**"]
    dates = f'台股 {day.year - 1911}/{day.month:02d}/{day.day:02d}'
    usable = [row for row in us_rows if row[0] <= day.isoformat()]
    if len(usable) >= 2:
        (_, previous), (when, value) = usable[-2], usable[-1]
        lines += ['', '### 美國｜10 年期公債殖利率',
                  f'**{value:.2f}%**　較前一交易日 {value - previous:+.2f} 個百分點']
        dates += f'｜美債 {when[5:7]}/{when[8:]}（美東）'
    sources = ['-# 來源：臺灣證券交易所 OpenAPI（依政府資料開放授權條款第1版）']
    if len(usable) >= 2:
        sources.append('-# 　　　美國財政部 Daily Treasury Par Yield Curve Rates')
    late = now.astimezone(TAIPEI).time() >= LATE_AFTER
    return {
        'title': ('補發｜' if late else '') + f'【收盤對帳單】 🧾 {day.month}/{day.day}（{WEEKDAYS[day.weekday()]}）',
        'description': '\n'.join(lines) + f'\n\n-# 資料日期：{dates}\n' + '\n'.join(sources),
        'color': 0xA99978,
        'footer': {'text': '台灣時間｜不構成投資建議'},
        'timestamp': now.astimezone(timezone.utc).isoformat(),
    }


def check_close(state: dict[str, Any], now: datetime, send: Callable[[dict[str, Any]], None],
                persist: Callable[[], None], fetch: Callable[[str], str] = http_text) -> str:
    """回傳本輪結果：sent／not_due／not_trading_day／waiting:<原因>／no_new_data／gave_up／us_missing+sent。

    只在台股交易日早上發（確認包觸發：台股交易日 07:00）：週末不查不發；平日休市照證交所休市表不發，
    前一個交易日的卡留到下一個交易日早上。證交所讀不到或兩個端點對不上時不發、等下一輪（不算整輪失敗）。
    """
    local = now.astimezone(TAIPEI)
    mine = state.setdefault(STATE_KEY, {})
    if local.time() < SEND_FROM:
        return 'not_due'
    if local.weekday() >= 5:
        return 'not_trading_day'
    if mine.get('checked_on') == local.date().isoformat() and mine.get('done'):
        return 'not_due'
    try:
        tw = taiex_close(fetch)
    except Exception as exc:  # 證交所連不上、日期或收盤對不上：不發，等下一輪
        if local.time() >= GIVE_UP_AFTER:
            mine.update(checked_on=local.date().isoformat(), done=True)
            persist()
            return 'gave_up'
        return 'waiting:' + type(exc).__name__
    if mine.get('last_date') and tw['date'].isoformat() <= mine['last_date']:
        if local.time() >= GIVE_UP_AFTER:
            mine.update(checked_on=local.date().isoformat(), done=True)
            persist()
            return 'gave_up'
        return 'no_new_data'
    if tw['date'] >= local.date():
        return 'no_new_data'  # 只發「前一個交易日」；當天的資料（若哪天提早出現）留到隔天早上
    if (local.date() - tw['date']).days > 5:
        return 'no_new_data'  # 第一次上線或長假後：太舊的資料不補發
    if local.time() >= GIVE_UP_AFTER:
        mine.update(checked_on=local.date().isoformat(), done=True)
        persist()
        return 'gave_up'
    # 平日休市（含「市場無交易，僅辦理結算交割」）不發；休市表讀不到就照發（週末已經擋掉）。
    try:
        closed = {day for day, _ in holidays(fetch)}
    except Exception:
        closed = set()
    if local.date() in closed:
        mine.update(checked_on=local.date().isoformat(), done=True)
        persist()
        return 'not_trading_day'
    try:
        us = treasury_10y(tw['date'], fetch)
        note = ''
    except Exception:
        us, note = [], 'us_missing+'
    card = build_close_card(tw, us, now)
    mine.update(last_date=tw['date'].isoformat(), checked_on=local.date().isoformat(), done=True)
    persist()  # 先記再發：寧可漏一則，不重發
    send(card)
    return note + 'sent'


# ---------- 台灣行事曆 ----------

def _rule(key: str, name: str, source: str, status: str) -> dict[str, Any]:
    return {'key': key, 'name': name, 'source': source, 'status': status, 'keywords': [], 'category': '台股'}


def _event(key: str, name: str, source: str, status: str, when: datetime, all_day: bool = False) -> dict[str, Any]:
    return {'id': f'{key}-{when.isoformat()}', 'title': name, 'time': when.astimezone(timezone.utc),
            'rule': _rule(key, name, source, status), 'all_day': all_day, 'calendar_source': '台灣行事曆'}


def holidays(fetch: Callable[[str], str] = http_text) -> list[tuple[date, str]]:
    """週一到週五的休市日（含「市場無交易，僅辦理結算交割」）；開始／最後交易日不算。"""
    out = []
    for row in json.loads(fetch(HOLIDAY_URL)):
        name = str(row.get('Name', '')).strip()
        day = roc_date(row['Date'])
        if day.weekday() >= 5 or name.endswith(('開始交易日', '最後交易日')):
            continue
        out.append((day, '市場無交易，僅辦理結算交割' if name.startswith('市場無交易') else name))
    return sorted(set(out))


def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(2 - first.weekday()) % 7 + 14)


def load_manual(path: Path = MANUAL_FILE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))


def tw_events(now: datetime, days: int = 10, fetch: Callable[[str], str] = http_text,
              manual: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[tuple[str, bool, str]]]:
    """今天起 days 天內的台灣項目＋來源狀態（給健康報告）。休市讀不到時，結算日照推算但不判斷撞期。"""
    statuses = []
    local = now.astimezone(TAIPEI)
    start, end = local.date(), local.date() + timedelta(days=days)
    manual = load_manual() if manual is None else manual
    try:
        closed = holidays(fetch)
        statuses.append(('證交所休市日', True, f'{len(closed)} 個平日休市'))
    except Exception as exc:
        closed = []
        statuses.append(('證交所休市日', False, f'{type(exc).__name__} / {exc}'))
    closed_days = {day for day, _ in closed}
    events = []
    for day, name in closed:
        if start <= day < end:
            events.append(_event('tw_holiday', f'台股休市（{name}）', HOLIDAY_PAGE, '證交所公告',
                                 datetime.combine(day, time(0, 0), TAIPEI), all_day=True))
    overrides = manual.get('settlement_overrides', {})
    for offset in range(0, 3):
        year, month = start.year + (start.month - 1 + offset) // 12, (start.month - 1 + offset) % 12 + 1
        rule_day = third_wednesday(year, month)
        label = f'台指期結算（{month} 月契約）'
        fixed = overrides.get(f'{year}-{month:02d}')
        if fixed:
            day = date.fromisoformat(fixed['date'])
            when = datetime.combine(day, time.fromisoformat(fixed.get('time', '13:30')), TAIPEI)
            item = _event('tw_settle', label, fixed.get('source', TAIFEX_PAGE), '期交所公告', when)
        elif rule_day in closed_days:
            day = rule_day
            item = _event('tw_settle', label + '：撞休市，依期交所公告', TAIFEX_PAGE, '依期交所公告',
                          datetime.combine(day, time(0, 0), TAIPEI), all_day=True)
        else:
            day = rule_day
            item = _event('tw_settle', label, TAIFEX_PAGE, '每月第三個星期三',
                          datetime.combine(day, time(13, 30), TAIPEI))
        if start <= day < end:
            events.append(item)
    # 名稱固定：管家用「台灣央行理監事會決議」這個名稱建 Discord 活動（schedule.cjs CORE），手動清單不能改名。
    for key, field, label in (('tw_cbc', 'cbc', CBC_NAME), ('tw_tsmc', 'tsmc', TSMC_NAME)):
        for row in manual.get(field, []):
            day = date.fromisoformat(row['date'])
            if start <= day < end:
                when = datetime.combine(day, time.fromisoformat(row['time']), TAIPEI)
                events.append(_event(key, label, row['source'], '依官方公告', when))
    statuses.append(('台灣行事曆手動清單', True,
                     f"央行 {len(manual.get('cbc', []))} 場、台積電 {len(manual.get('tsmc', []))} 場（官方公布後手動更新）"))
    return sorted(events, key=lambda e: e['time']), statuses
