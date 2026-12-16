"""Daily and weekly Discord market summaries using free public data."""

from __future__ import annotations
from sender_identity import sender_name
import slim_policy

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from config import BLS_CALENDAR_URL, TAIPEI_ZONE
from notifier import NY, classify, fetch_extended_calendar, http_text, parse_bls_calendar
from market_brief_data import collect_dashboard, collect_weekly_dashboard
from notification_format import apply_delivery_format

TAIPEI = ZoneInfo(TAIPEI_ZONE)
SCHEDULE_STATE = Path(os.getenv("MARKET_SUMMARY_STATE_FILE", ".state/market-summaries.json"))
BLS_CALENDAR_MIRRORS = (
    BLS_CALENDAR_URL,
    f"{BLS_CALENDAR_URL}?download=1",
)
FAIR_ECONOMY_CALENDARS = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
)
AUXILIARY_SOURCE = "公開行事曆輔助"  # same label as notifier.fetch_public_calendar


class BLSMonthlyParser(HTMLParser):
    """Collect text from BLS monthly schedule table rows."""

    def __init__(self) -> None:
        super().__init__()
        self.in_row = False
        self.parts: list[str] = []
        self.rows: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.in_row, self.parts = True, []

    def handle_data(self, data: str) -> None:
        if self.in_row and data.strip():
            self.parts.append(data.strip())

    def handle_endtag(self, tag: str) -> None:
        if tag == "tr" and self.in_row:
            self.rows.append(" ".join(self.parts))
            self.in_row = False


def parse_bls_month_page(source: str) -> list[dict[str, Any]]:
    parser = BLSMonthlyParser()
    parser.feed(source)
    events: list[dict[str, Any]] = []
    pattern = re.compile(
        r"(?P<date>(?:Monday|Tuesday|Wednesday|Thursday|Friday),\s+"
        r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+"
        r"\d{1,2},\s+\d{4})\s+(?P<time>\d{1,2}:\d{2}\s+[AP]M)", re.I
    )
    for row in parser.rows:
        rule = classify(row)
        match = pattern.search(row)
        if not rule or not match:
            continue
        local = datetime.strptime(
            f"{match.group('date')} {match.group('time')}", "%A, %B %d, %Y %I:%M %p"
        ).replace(tzinfo=NY)
        events.append({
            "id": hashlib.sha256(row.encode("utf-8")).hexdigest(),
            "title": row[:match.start()].strip(),
            "time": local.astimezone(timezone.utc),
            "rule": rule,
        })
    return events


def official_calendar_fallback(now: datetime, days: int) -> list[dict[str, Any]]:
    end = now + timedelta(days=days)
    months = {(now.astimezone(NY).year, now.astimezone(NY).month),
              (end.astimezone(NY).year, end.astimezone(NY).month)}
    events: list[dict[str, Any]] = []
    for year, month in sorted(months):
        url = f"https://www.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
        try:
            events.extend(parse_bls_month_page(http_text(url)))
        except Exception:
            continue
    return events


def parse_fair_economy_calendar(data: Any) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for item in data if isinstance(data, list) else []:
        if str(item.get("country", "")).upper() != "USD":
            continue
        title = str(item.get("title", ""))
        aliases = {
            "cpi": "consumer price index",
            "ppi": "producer price index",
            "non-farm": "employment situation",
            "unemployment rate": "employment situation",
            "advance gdp": "gross domestic product",
            "final gdp": "gross domestic product",
            "prelim gdp": "gross domestic product",
            # Same aliases as the daily calendar (notifier.fetch_public_calendar).
            "core pce": "personal consumption expenditures",
            "pce price": "personal consumption expenditures",
        }
        lower_title = title.lower()
        if "fomc" in lower_title and any(word in lower_title for word in ("speaks", "speech", "member")):
            expanded = "governor speaks"
        elif "fomc" in lower_title:
            expanded = title + " fomc monetary policy statement"
        else:
            expanded = title + " " + " ".join(value for key, value in aliases.items() if key in lower_title)
        rule = classify(expanded)
        if not rule:
            continue
        try:
            event_time = datetime.fromisoformat(str(item["date"]).replace("Z", "+00:00"))
            if event_time.tzinfo is None:
                event_time = event_time.replace(tzinfo=NY)
        except (KeyError, ValueError):
            continue
        events.append({
            "id": hashlib.sha256(f"{title}|{event_time.isoformat()}".encode()).hexdigest(),
            "title": title,
            "time": event_time.astimezone(timezone.utc),
            "rule": rule,
            "calendar_source": AUXILIARY_SOURCE,
        })
    return events


def public_calendar_fallback() -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for url in FAIR_ECONOMY_CALENDARS:
        try:
            events.extend(parse_fair_economy_calendar(http_json(url)))
        except Exception:
            continue
    return events


def public_calendar_fallback_with_status() -> tuple[list[dict[str, Any]], bool]:
    """Return whether at least one public calendar responded, even with no matching events."""
    events: list[dict[str, Any]] = []
    succeeded = False
    for url in FAIR_ECONOMY_CALENDARS:
        try:
            payload = http_json(url)
            succeeded = True
            events.extend(parse_fair_economy_calendar(payload))
        except Exception:
            continue
    return events, succeeded


def http_json(url: str) -> Any:
    request = Request(url, headers={"User-Agent": "macro-discord-notifier/3.0"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def current_market() -> dict:
    from exchange_market_data import prefer, spot
    return {coin: {**(row := prefer(lambda venue: spot(http_json, coin, venue))), 'change': row['change_24h']}
            for coin in ('BTC', 'ETH')}


def weekly_market() -> dict:
    from exchange_market_data import weekly_prices
    return {coin: {**(row := weekly_prices(http_json, coin)), 'change': row['change_7d']} for coin in ('BTC', 'ETH')}


def official_schedule_events(now: datetime) -> tuple[list[dict[str, Any]], list[tuple[str, bool, str]]]:
    """BEA／Census／Fed official schedules, the same rows the 07:00 daily calendar reads.

    BLS does not publish PCE/GDP/FOMC dates, so without these the Sunday week
    calendar missed PCE on 2026-11-22 while the daily calendar listed it.
    """
    try:
        return fetch_extended_calendar(now)
    except Exception as exc:
        return [], [("官方延伸排程", False, f"{type(exc).__name__} / {exc}")]


def prefer_official_schedules(events: list[dict[str, Any]], official: list[dict[str, Any]],
                              now: datetime) -> list[dict[str, Any]]:
    """Official rows come first; a public-calendar row of a release that the official
    schedule still lists ahead is dropped, so a stale date after a reschedule is
    never shown. Public rows only fill releases the official sources did not confirm."""
    confirmed = {event["rule"]["key"] for event in official if event["time"] >= now}
    return official + [event for event in events
                       if event.get("calendar_source") != AUXILIARY_SOURCE or event["rule"]["key"] not in confirmed]


def upcoming_events(now: datetime, days: int,
                    official_statuses: list[tuple[str, bool, str]] | None = None) -> tuple[list[dict[str, Any]], str | None]:
    events: list[dict[str, Any]] = []
    # BLS occasionally rejects requests from shared cloud IPs. Try the official
    # calendar endpoint more than once, then its official download variant.
    for url in BLS_CALENDAR_MIRRORS:
        for attempt in range(2):
            try:
                events = parse_bls_calendar(http_text(url))
                if events:
                    break
            except Exception:
                if attempt == 0:
                    time.sleep(1)
        if events:
            break
    if not events:
        events = official_calendar_fallback(now, days)
    public_succeeded = False
    if not events:
        events, public_succeeded = public_calendar_fallback_with_status()
    if not events and not public_succeeded:
        return [], "官方行事曆目前未完成同步，系統將於下次排程自動重試。"
    official, statuses = official_schedule_events(now)
    if official_statuses is not None:
        official_statuses.extend(statuses)
    events = prefer_official_schedules(events, official, now)
    end = now + timedelta(days=days)
    filtered = sorted((event for event in events if now <= event["time"] < end), key=lambda item: item["time"])
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, datetime, str]] = set()
    for event in filtered:
        # Different Fed officials can speak at the same time. Preserve their
        # names/titles while still collapsing duplicated calendar entries.
        identity = event["title"].strip().lower() if event["rule"]["key"] == "fed_official" else ""
        key = (event["rule"]["key"], event["time"].replace(second=0, microsecond=0), identity)
        if key not in seen:
            seen.add(key)
            unique.append(event)
    return unique, None


def market_lines(market: dict[str, dict[str, float]] | None, error: str | None) -> str:
    if error or not market:
        return f"⚠️ {error or '市場資料暫時無法取得'}"
    lines = []
    for symbol in ("BTC", "ETH"):
        item = market[symbol]
        if item.get('change') is None:
            lines.append(f"⚪ **{symbol}**　{item['price']:,.2f} {item.get('quote_currency', 'USD')}　漲跌幅暫缺")
            continue
        marker = "🟢" if item["change"] >= 0 else "🔴"
        lines.append(f"{marker} **{symbol}**　{item['price']:,.2f} {item.get('quote_currency', 'USD')}　`{item['change']:+.2f}%`")
    return "\n".join(lines)


def money(value: float) -> str:
    if value is None:
        return '暫缺'
    value = float(value)
    if abs(value) >= 1_000_000_000_000:
        return f"${value / 1_000_000_000_000:.2f}T"
    if abs(value) >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    return f"${value:,.0f}"


def unavailable(dashboard: dict[str, Any], key: str) -> str:
    error = dashboard.get("errors", {}).get(key, "來源暫時無法取得")
    return f"⚠️ 暫時無法取得（{error}）"


def crypto_detail_lines(dashboard: dict[str, Any]) -> str:
    from market_brief_v2 import price_lines
    return price_lines(dashboard, None, datetime.now(timezone.utc), False)


def derivatives_lines(dashboard: dict[str, Any]) -> str:
    from market_brief_v2 import contract_lines
    return contract_lines(dashboard, datetime.now(timezone.utc), False)


def breadth_lines(dashboard: dict[str, Any]) -> str:
    global_data = dashboard.get("global")
    sentiment = dashboard.get("sentiment")
    lines = []
    if global_data:
        lines.append(
            f"總市值 **{money(global_data['market_cap'])}**　`{global_data['market_cap_change_24h']:+.2f}%`\n"
            f"24h 成交量 {money(global_data['volume_24h'])}　BTC 市占 `{global_data['btc_dominance']:.2f}%`"
        )
    else:
        lines.append(unavailable(dashboard, "global"))
    if sentiment:
        labels = {
            "Extreme Fear": "極度恐慌", "Fear": "恐慌", "Neutral": "中性",
            "Greed": "貪婪", "Extreme Greed": "極度貪婪",
        }
        classification = labels.get(sentiment["classification"], sentiment["classification"])
        lines.append(f"恐慌貪婪 **{sentiment['value']}／100**　{classification}")
    else:
        lines.append(unavailable(dashboard, "sentiment"))
    return "\n".join(lines)


def traditional_lines(dashboard: dict[str, Any]) -> str:
    data = dashboard.get("traditional")
    if not data:
        return unavailable(dashboard, "traditional")
    return "\n".join([
        f"**DXY**　{data['DXY']['price']:.3f}　`{data['DXY']['change']:+.2f}%`",
        f"**美債 10Y**　{data['US10Y']['price']:.3f}%　`{data['US10Y']['change_bp']:+.1f} bp`",
        f"**黃金期貨**　${data['GOLD']['price']:,.2f}　`{data['GOLD']['change']:+.2f}%`",
        f"**Nasdaq**　{data['NASDAQ']['price']:,.2f}　`{data['NASDAQ']['change']:+.2f}%`",
    ])


def risk_status_lines(dashboard: dict[str, Any]) -> str:
    stablecoins = dashboard.get("stablecoins")
    exchange = dashboard.get("exchange_risk")
    lines = []
    if stablecoins:
        parts = []
        for symbol in ("USDT", "USDC"):
            price = stablecoins[symbol]
            marker = "✅" if abs(price - 1) < 0.005 else "⚠️"
            parts.append(f"{marker} {symbol} `${price:.4f}`")
        lines.append("　".join(parts))
    else:
        lines.append(unavailable(dashboard, "crypto"))
    if exchange:
        if exchange["active_count"]:
            lines.append(f"⚠️ Coinbase 未解決事件 {exchange['active_count']} 件：{'、'.join(exchange['names'])}")
        else:
            lines.append("✅ Coinbase 官方狀態目前無未解決事件")
    else:
        lines.append(unavailable(dashboard, "exchange_risk"))
    return "\n".join(lines)


def flow_lines(dashboard: dict[str, Any]) -> str:
    etf = dashboard.get("etf")
    eth_etf = dashboard.get("eth_etf")
    liquidations = dashboard.get("liquidations")
    lines = []
    if etf:
        direction = "淨流入" if etf["net_flow_musd"] >= 0 else "淨流出"
        lines.append(
            f"**美國現貨 BTC ETF**　{etf['date']:%m/%d} {direction} `${abs(etf['net_flow_musd']):,.1f}M`"
        )
    else:
        lines.append("BTC ETF：" + unavailable(dashboard, "etf"))
    if eth_etf:
        direction = "淨流入" if eth_etf["net_flow_musd"] >= 0 else "淨流出"
        lines.append(
            f"**美國現貨 ETH ETF**　{eth_etf['date']:%m/%d} {direction} `${abs(eth_etf['net_flow_musd']):,.1f}M`"
        )
    else:
        lines.append("ETH ETF：" + unavailable(dashboard, "eth_etf"))
    if liquidations:
        lines.append(
            f"**24h 清算（{liquidations['scope']}）**　{money(liquidations['total_usd'])}\n"
            f"└ 多單 {money(liquidations['long'])}　空單 {money(liquidations['short'])}"
        )
    else:
        lines.append("清算：" + unavailable(dashboard, "liquidations"))
    return "\n".join(lines)


def weekly_crypto_lines(dashboard: dict[str, Any]) -> str:
    from market_brief_v2 import price_lines
    return price_lines(dashboard, None, datetime.now(timezone.utc), True)


def weekly_breadth_lines(dashboard: dict[str, Any]) -> str:
    global_data = dashboard.get("global")
    sentiment = dashboard.get("weekly_sentiment")
    lines = []
    if global_data:
        lines.append(f"目前總市值 **{money(global_data['market_cap'])}**　BTC 市占 `{global_data['btc_dominance']:.2f}%`")
    else:
        lines.append(unavailable(dashboard, "global"))
    if sentiment:
        delta = sentiment["value"] - sentiment["previous_value"]
        lines.append(f"恐慌貪婪　`{sentiment['previous_value']} → {sentiment['value']}`　週變化 `{delta:+d}`")
    else:
        lines.append(unavailable(dashboard, "weekly_sentiment"))
    return "\n".join(lines)


def weekly_derivatives_lines(dashboard: dict[str, Any]) -> str:
    from market_brief_v2 import contract_lines
    return contract_lines(dashboard, datetime.now(timezone.utc), True)


def weekly_traditional_lines(dashboard: dict[str, Any]) -> str:
    data = dashboard.get("traditional")
    if not data:
        return unavailable(dashboard, "traditional")
    return "\n".join([
        f"**DXY**　{data['DXY']['price']:.3f}　`{data['DXY']['change_7d']:+.2f}%`",
        f"**美債 10Y**　{data['US10Y']['price']:.3f}%　`{data['US10Y']['change_7d_bp']:+.1f} bp`",
        f"**黃金期貨**　${data['GOLD']['price']:,.2f}　`{data['GOLD']['change_7d']:+.2f}%`",
        f"**Nasdaq**　{data['NASDAQ']['price']:,.2f}　`{data['NASDAQ']['change_7d']:+.2f}%`",
    ])


def weekly_etf_lines(dashboard: dict[str, Any]) -> str:
    lines = []
    for key, symbol in (("weekly_btc_etf", "BTC"), ("weekly_eth_etf", "ETH")):
        item = dashboard.get(key)
        if not item:
            lines.append(f"{symbol} ETF：" + unavailable(dashboard, key))
            continue
        direction = "淨流入" if item["net_flow_musd"] >= 0 else "淨流出"
        lines.append(
            f"**美國現貨 {symbol} ETF**　{direction} `${abs(item['net_flow_musd']):,.1f}M`\n"
            f"└ {item['start_date']:%m/%d}～{item['end_date']:%m/%d}　"
            f"{item['inflow_days']} 日流入／{item['outflow_days']} 日流出"
        )
    return "\n".join(lines)


def weekly_outlook_lines(dashboard: dict[str, Any], events: list[dict[str, Any]], event_error: str | None) -> str:
    notes = []
    coins = dashboard.get("weekly_crypto") or {}
    if all((coins.get(c) or {}).get("change_7d") is not None for c in ("BTC", "ETH")):
        leader = "ETH" if coins["ETH"]["change_7d"] > coins["BTC"]["change_7d"] else "BTC"
        notes.append(f"{leader} 本週相對強勢，下週留意強弱是否延續。")
    derivatives = dashboard.get("weekly_derivatives") or {}
    crowded = [s for s, item in derivatives.items() if item.get("funding_avg_7d") is not None and abs(item["funding_avg_7d"]) >= 0.03]
    if crowded:
        notes.append(f"{'／'.join(crowded)} 週平均資金費率偏高，留意擁擠部位反向擠壓。")
    for key, symbol in (("weekly_btc_etf", "BTC"), ("weekly_eth_etf", "ETH")):
        item = dashboard.get(key)
        if item and item["net_flow_musd"] < 0:
            notes.append(f"{symbol} ETF 近五個交易日呈淨流出，留意機構資金動能。")
    if events and not event_error:
        notes.append(f"未來七日有 {len(events)} 項追蹤中的重要總經事件，公布前後留意波動。")
    elif event_error:
        notes.append("總經行事曆尚未完成同步，下週事件風險目前無法確認。")
    if not notes:
        notes.append("目前週度監測項目未出現明顯極端訊號，下週仍應管理部位與槓桿。")
    return "\n".join(f"• {note}" for note in notes[:4])


def risk_summary(dashboard: dict[str, Any], events: list[dict[str, Any]], event_error: str | None) -> str:
    notes = []
    sentiment = dashboard.get("sentiment")
    if sentiment and sentiment["value"] <= 25:
        notes.append("市場情緒處於極度恐慌區，短線波動與非理性拋售風險較高。")
    elif sentiment and sentiment["value"] >= 75:
        notes.append("市場情緒處於極度貪婪區，追價與回撤風險提高。")
    derivatives = dashboard.get("derivatives") or {}
    crowded = [symbol for symbol, item in derivatives.items() if item.get("funding_rate") is not None and abs(item["funding_rate"]) >= 0.05]
    if crowded:
        notes.append(f"{'／'.join(crowded)} 資金費率偏高，留意擁擠部位反向擠壓。")
    stablecoins = dashboard.get("stablecoins") or {}
    deviated = [symbol for symbol, price in stablecoins.items() if abs(price - 1) >= 0.005]
    if deviated:
        notes.append(f"{'／'.join(deviated)} 偏離 1 美元超過 0.5%，留意流動性與充提狀態。")
    exchange = dashboard.get("exchange_risk") or {}
    if exchange.get("active_count"):
        notes.append("交易所官方狀態頁有未解決事件，操作前請確認服務狀態。")
    if events and not event_error:
        notes.append(f"未來三日有 {len(events)} 項追蹤中的重要總經事件，公布前後留意滑價。")
    elif event_error:
        notes.append("總經行事曆尚未完成同步，未來三日事件風險目前無法確認。")
    if not notes:
        notes.append("目前監測項目未出現明顯極端訊號；仍請依自身風險承受度管理部位。")
    errors = dashboard.get("errors", {})
    if errors:
        notes.append(f"部分資料來源暫缺：{'、'.join(errors)}；結論未使用猜測值補齊。")
    return "\n".join(f"• {note}" for note in notes[:4])


def event_display_name(event: dict[str, Any]) -> str:
    if event["rule"]["key"] != "fed_official":
        return event["rule"]["name"]
    title = re.sub(r"\s+", " ", str(event.get("title", "")).strip())
    match = re.match(r"FOMC Member (.+?) Speaks(?:\b.*)?$", title, re.I)
    if match:
        return f"聯準會官員 {match.group(1)} 發言（{title}）"
    return f"聯準會官員談話（{title}）" if title else event["rule"]["name"]


def event_lines(events: list[dict[str, Any]], error: str | None, empty: str) -> str:
    if error:
        return f"🗓️ {error}"
    if not events:
        return empty
    return "\n".join(
        f"• `{event['time'].astimezone(TAIPEI):%m/%d %H:%M}`　{event_display_name(event)}"
        for event in events[:8]
    )


def build_embed(period: str, now: datetime, market: dict[str, dict[str, float]] | None,
                market_error: str | None, events: list[dict[str, Any]], event_error: str | None,
                dashboard: dict[str, Any] | None = None) -> dict[str, Any]:
    if slim_policy.enabled():
        return slim_policy.summary_card(period, now, market, market_error, events, event_error, dashboard)
    local = now.astimezone(TAIPEI)
    daily = period == "daily"
    fields = [
        {"name": "📊 BTC／ETH 市場概況", "value": market_lines(market, market_error), "inline": False},
        {"name": "🗓️ 未來三日重要總經事件" if daily else "🗓️ 未來七日總經事件",
         "value": event_lines(events, event_error, "✅ 目前沒有符合條件的官方重要事件。"), "inline": False},
    ]
    if dashboard and daily:
        fields = [
            {"name": "📊 BTC／ETH 價格與成交", "value": crypto_detail_lines(dashboard), "inline": False},
            {"name": "⚙️ 衍生品部位", "value": derivatives_lines(dashboard), "inline": False},
            {"name": "🌐 市場廣度與情緒", "value": breadth_lines(dashboard), "inline": False},
            {"name": "🏛️ 傳統市場", "value": traditional_lines(dashboard), "inline": False},
            {"name": "🗓️ 未來三日重要總經事件",
             "value": event_lines(events, event_error, "✅ 目前沒有符合條件的官方重要事件。"), "inline": False},
            {"name": "🛡️ 穩定幣與交易所狀態", "value": risk_status_lines(dashboard), "inline": False},
            {"name": "💸 ETF 資金流與清算", "value": flow_lines(dashboard), "inline": False},
            {"name": "🧭 今日風險摘要", "value": risk_summary(dashboard, events, event_error), "inline": False},
        ]
    elif dashboard:
        fields = [
            {"name": "📊 BTC／ETH 本週表現", "value": weekly_crypto_lines(dashboard), "inline": False},
            {"name": "🌐 本週市場廣度與情緒", "value": weekly_breadth_lines(dashboard), "inline": False},
            {"name": "⚙️ 衍生品週度狀態", "value": weekly_derivatives_lines(dashboard), "inline": False},
            {"name": "🏛️ 傳統市場本週表現", "value": weekly_traditional_lines(dashboard), "inline": False},
            {"name": "💸 BTC／ETH ETF 近五個交易日", "value": weekly_etf_lines(dashboard), "inline": False},
            {"name": "🗓️ 未來七日重要總經事件",
             "value": event_lines(events, event_error, "✅ 目前沒有符合條件的官方重要事件。"), "inline": False},
            {"name": "🛡️ 當前穩定幣與交易所狀態", "value": risk_status_lines(dashboard), "inline": False},
            {"name": "🧭 下週風險展望", "value": weekly_outlook_lines(dashboard, events, event_error), "inline": False},
        ]
    fields.extend([
        {"name": "🔎 閱讀方式", "value": (
            "數據只描述市場狀態，不等同交易訊號；清算為 OKX 可觀測範圍，ETF 為最近完成更新的美國交易日。"
            if daily else "週報使用七日變化與最近五個 ETF 交易日；總市值、BTC 市占與 OI 為目前快照。"
        ), "inline": False},
        {"name": "🔗 原始資料", "value": (
            "[Bitget](https://www.bitget.com/)｜[幣安](https://www.binance.com/)｜[CoinGecko全市場](https://www.coingecko.com/)｜"
            "[恐慌貪婪](https://alternative.me/crypto/fear-and-greed-index/)｜"
            "[美國財政部](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/)｜"
            "[Yahoo Finance](https://finance.yahoo.com/)｜[Farside](https://farside.co.uk/btc/)｜"
            "[Coinbase Status](https://status.coinbase.com/)｜"
            "[BLS](https://www.bls.gov/schedule/news_release/)／[Forex Factory](https://www.forexfactory.com/calendar)"
        ), "inline": False},
    ])
    return {
        "author": {"name": "MARKET BRIEF｜市場摘要"},
        "title": f"{'📅 每日市場重點' if daily else '🗓️ 每週市場摘要'}｜{local:%Y/%m/%d}",
        "description": "以下數字來自免費公開資料；來源異常時保留警告，不以舊資料或推測值代替。",
        "color": 0x3498DB if daily else 0x8E44AD,
        "fields": fields,
        "footer": {"text": "台灣時間｜免費公開資料｜僅供資訊參考，不構成投資建議"},
        "timestamp": now.isoformat(),
    }


def send(webhook: str, embed: dict[str, Any], dry_run: bool, ping_role: str | None = None) -> None:
    channel_key = "weekly_market" if any(word in str(embed.get("title", "")) for word in ("每週", "本週")) else "daily_market"
    card = apply_delivery_format(embed, channel_key)
    payload = {"username": sender_name(channel_key), "embeds": [card], "allowed_mentions": {"parse": []}}
    if ping_role:
        # 只 @ 指定的自選通知身分組（目前只有價格快訊），不解析其他提及。
        if not re.fullmatch(r"\d{17,20}", str(ping_role)):
            raise ValueError("ping_role must be a Discord role id")
        payload["content"] = f"<@&{ping_role}>"
        payload["allowed_mentions"] = {"parse": [], "roles": [str(ping_role)]}
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    request = Request(webhook + ("&" if "?" in webhook else "?") + "wait=true",
                      data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json", "User-Agent": "macro-discord-notifier/3.0"},
                      method="POST")
    with urlopen(request, timeout=30):
        pass


def run(period: str, now: datetime, dry_run: bool = False, history=None, calendar_posted: bool = False):
    secret = "DISCORD_DAILY_SUMMARY_WEBHOOK_URL" if period == "daily" else "DISCORD_WEEKLY_SUMMARY_WEBHOOK_URL"
    webhook = os.environ.get(secret)
    if not webhook and not dry_run:
        raise RuntimeError(f"缺少 {secret}")
    dashboard = collect_dashboard(now) if period == "daily" else collect_weekly_dashboard(now)
    if calendar_posted:
        dashboard['next_week_calendar_posted'] = True
    if period == "daily" and dashboard.get("crypto"):
        market = {symbol: {"price": item["price"], "change": item["change_24h"]}
                  for symbol, item in dashboard["crypto"].items() if item.get("price") is not None}
        market_error = None
    else:
        try:
            market = weekly_market() if period == "weekly" else current_market()
            market_error = None
        except Exception as exc:
            market, market_error = None, f"Bitget／幣安暫時無法取得（{type(exc).__name__}）"
    events, event_error = upcoming_events(now, 3 if period == "daily" else 7)
    if slim_policy.enabled():
        from market_brief_v2 import add_context, news_review
        add_context(dashboard, history, now)
        if period == 'weekly':
            dashboard['news_review'] = news_review(os.getenv('CRYPTO_NEWS_STATE_FILE', '.state/crypto-news.json'), now)
        # Keep the same independently verified chair policy as the daily calendar.
        import fed_speech_policy
        calendar_state = {}
        events, policy_status = fed_speech_policy.enrich(events, calendar_state, now, http_text)
        if any(not row[2] for row in policy_status):
            event_error = event_error or '主席政策談話尚未完整確認'
    embed = build_embed(period, now, market, market_error, events, event_error, dashboard)
    if os.environ.get("MARKET_SUMMARY_TEST") == "1":
        embed["title"] = f"🧪 測試｜{embed['title']}"
        embed["description"] = "這是測試頻道預覽，不是正式公告。\n" + embed["description"]
    if period == "daily" and not slim_policy.enabled():
        # 匯入延後到執行期，避免與分析模組互相匯入。
        from analysis_notifier import technical_snapshot, technical_view
        lines = []
        for symbol in ("BTC", "ETH"):
            try:
                item = technical_snapshot(symbol)
                trend, momentum = technical_view(item)
                lines.append(f"**{symbol}** {trend}｜RSI(14) {item['rsi']:.1f}（{momentum}）\n"
                             f"SMA20 {item['sma20']:,.2f} USDT｜SMA50 {item['sma50']:,.2f} USDT\n"
                             f"20 日區間 {item['low20']:,.2f}～{item['high20']:,.2f} USDT｜來源 {item.get('source') or '暫缺'}")
            except Exception:
                lines.append(f"⚠️ {symbol} 技術資料暫缺，未使用推測值。")
        embed["fields"].insert(1, {"name": "📐 BTC／ETH 技術狀態（已收盤日線）", "value": "\n\n".join(lines), "inline": False})
    send(webhook or "https://discord.invalid/webhook", embed, dry_run)
    if slim_policy.enabled():
        from market_brief_v2 import snapshot
        return snapshot(dashboard, now)
    return None


def run_scheduled(now: datetime) -> list[str]:
    """Send each due summary once, even when a delayed scheduler retries."""
    local = now.astimezone(TAIPEI)
    try:
        state = json.loads(SCHEDULE_STATE.read_text(encoding="utf-8"))
        initialized = True
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
        initialized = False
    today = local.date().isoformat()
    week = f"{local:%G-W%V}"
    if not initialized:
        if local.hour >= 7:
            state["daily"] = today
        if local.weekday() == 0 and local.hour >= 7:
            state["weekly"] = week
        SCHEDULE_STATE.parent.mkdir(parents=True, exist_ok=True)
        SCHEDULE_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return []

    sent: list[str] = []
    history = state.setdefault('brief_history', [])
    def remember(result):
        if isinstance(result, dict) and result.get('at'):
            history.append(result)
            from etf_followup import remember as remember_etf
            remember_etf(state, result, now)
        cutoff = (now - timedelta(days=9)).isoformat()
        history[:] = [r for r in history if r.get('at', '') >= cutoff]
    if local.hour >= 7 and state.get("daily") != today and not (slim_policy.enabled() and local.weekday() == 0):
        remember(run("daily", now, history=history) if slim_policy.enabled() else run("daily", now))
        state["daily"] = today
        sent.append("daily")
    if local.weekday() == 0 and local.hour >= 7 and state.get("weekly") != week:
        remember(run("weekly", now, history=history, calendar_posted=state.get('next_week_calendar') == week)
                 if slim_policy.enabled() else run("weekly", now))
        state["weekly"] = week
        sent.append("weekly")
    def persist():
        SCHEDULE_STATE.parent.mkdir(parents=True, exist_ok=True)
        SCHEDULE_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    persist()  # A later ETF request/send failure cannot replay today's daily brief.
    if slim_policy.enabled():
        from etf_followup import check
        from market_brief_data import etf_flow_snapshot, FARSIDE_BTC, FARSIDE_ETH
        if check(state, now, lambda symbol: etf_flow_snapshot(FARSIDE_BTC if symbol == 'BTC' else FARSIDE_ETH),
                 lambda card: send(os.environ['DISCORD_DAILY_SUMMARY_WEBHOOK_URL'],card,False), persist):
            sent.append('etf_update')
        # 2026-11-15 本人確認：價格大波動快訊（24h ±5%／±10%、1h ±3%，一天最多 3 則）。
        import price_move_alert
        from exchange_market_data import prefer, spot
        from market_brief_data import get_json, derivatives_snapshot, fear_greed_snapshot
        def price_context():
            context = {}
            for key, fetch in (('derivatives', derivatives_snapshot), ('sentiment', fear_greed_snapshot)):
                try:
                    context[key] = fetch()
                except Exception:
                    pass
            return context
        if price_move_alert.check(state, now, lambda coin: prefer(lambda venue: spot(get_json, coin, venue)), price_context,
                                  lambda card: send(os.environ['DISCORD_DAILY_SUMMARY_WEBHOOK_URL'], card, False,
                                                    ping_role=price_move_alert.PING_ROLE), persist):
            sent.append('price_alert')
        # 2026-11-15 本人確認：週日 20:00 在🏦｜數據有話說發下週行事曆。
        import next_week_calendar
        def week_events():
            official_statuses = []
            events, error = upcoming_events(now, 9, official_statuses)
            if any(not healthy for _, healthy, _ in official_statuses):
                error = error or '官方排程尚未完整確認'  # 卡面加註「未列出不代表沒有事件」
            import fed_speech_policy
            events, policy_status = fed_speech_policy.enrich(events, {}, now, http_text)
            if any(not row[2] for row in policy_status):
                error = error or '主席政策談話尚未完整確認'
            # 2026-12-17 本人選：下週行事曆加台灣項目（休市、台指期結算、央行、台積電）。
            if os.environ.get('TW_CALENDAR', '0') == '1':  # 工作流程才開；測試不連網
                try:
                    import tw_market
                    taiwan, tw_status = tw_market.tw_events(now, days=9)
                    events = sorted([*events, *taiwan], key=lambda e: e['time'])
                    if any(not healthy for _, healthy, _ in tw_status):
                        error = error or '台股休市日尚未確認'
                except Exception:
                    error = error or '台灣行事曆尚未確認'
            return events, error
        if os.environ.get('DISCORD_WEBHOOK_URL') and next_week_calendar.check(
                state, now, week_events, lambda card: send_macro(os.environ['DISCORD_WEBHOOK_URL'], card), persist):
            sent.append('next_week_calendar')
    return sent


def send_macro(webhook: str, embed: dict[str, Any]) -> None:
    """下週行事曆走總經頻道（🏦｜數據有話說）的格式與署名。"""
    card = apply_delivery_format(embed, 'macro_alerts')
    payload = {"username": sender_name('macro_alerts'), "embeds": [card], "allowed_mentions": {"parse": []}}
    request = Request(webhook + ("&" if "?" in webhook else "?") + "wait=true",
                      data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json", "User-Agent": "macro-discord-notifier/3.0"},
                      method="POST")
    with urlopen(request, timeout=30):
        pass


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--period", choices=("daily", "weekly"))
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.scheduled:
        sent = run_scheduled(datetime.now(timezone.utc))
        print("完成：排程摘要 " + ("、".join(sent) if sent else "本輪無需發送"))
    elif args.period:
        run(args.period, datetime.now(timezone.utc), args.dry_run)
    else:
        parser.error("請指定 --period 或 --scheduled")


if __name__ == "__main__":
    main()
