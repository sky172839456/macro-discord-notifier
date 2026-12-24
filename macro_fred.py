"""其他總經結果卡的 FRED 備援（2026-12-24 本人：「其他總經卡也加備援」）。

原來源照舊優先。公布 15 分鐘後還沒發出該項結果，才改讀 FRED 轉載的同一份官方數列，
數字一律取「公布當天的版本」，口徑和版面跟原本的卡相同。
FOMC 不做：FRED 的利率目標隔天才更新，維持不變時也看不出有開會。
初領失業金在 claims_fred（每週一次、日期規則不同），連線與遮金鑰的寫法共用那邊。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

import claims_fred
from cpi_release import index_metrics, previous_period

NY, TAIPEI = claims_fred.NY, claims_fred.TAIPEI
GRACE = timedelta(minutes=15)       # 先讓原來源發；FRED 不搶
WINDOW = claims_fred.WINDOW         # 48 小時，跟補發期限相同
RECENT_DAYS = 7                     # 這幾天內已發過同一項，就不再查
IDLE_POLL = timedelta(minutes=55)   # 行事曆沒有列這項時，約一小時查一次，不每 5 分鐘查
VINTAGE_DAYS = 28
# 每項：FRED 數列（第一個是主數據）、紐約時間公布時刻
SPECS: dict[str, dict[str, Any]] = {
    "cpi": {"series": ("CPIAUCSL", "CPIAUCNS"), "time": (8, 30)},
    "ppi": {"series": ("PPIFIS", "PPIFID"), "time": (8, 30)},
    "jobs": {"series": ("PAYEMS", "UNRATE"), "time": (8, 30)},
    "jolts": {"series": ("JTSJOL",), "time": (10, 0)},
    "pce": {"series": ("PCEPI", "PCEPILFE"), "time": (8, 30)},
    "gdp": {"series": ("A191RL1Q225SBEA", "GDPC1"), "time": (8, 30), "vintage_days": 110},
    "retail": {"series": ("RSAFS",), "time": (8, 30)},
    "durable": {"series": ("DGORDER",), "time": (8, 30)},
    "industrial": {"series": ("INDPRO", "TCU"), "time": (9, 15)},
}
Rows = list[dict[str, Any]]


def number(row: dict[str, Any]) -> float | None:
    return None if row["value"] == "." else float(row["value"])


def on_day(rows: Rows, day: date) -> dict[tuple[int, int], dict[str, Any]]:
    """公布當天看得到的版本，一個月（季）一筆。"""
    return {(row["week"].year, row["week"].month): row for row in rows if row["start"] <= day <= row["end"]}


def release_day(key: str, rows_by_series: list[Rows]) -> tuple[tuple[int, int], date] | None:
    """最新資料期與它的公布日；同一次公布的數列要齊，缺一條就等下一輪。"""
    newest = []
    for rows in rows_by_series:
        weeks = [row["week"] for row in rows if number(row) is not None]
        if not weeks:
            return None
        newest.append(max(weeks))
    if len(set(newest)) != 1:
        return None
    starts = [[row["start"] for row in rows if row["week"] == newest[0]] for rows in rows_by_series]
    # GDP 每季公布三次，後兩次是同一季的新版本；其餘項目只認第一次出現，之後的修正不算新公布。
    day = max(max(s) for s in starts) if key == "gdp" else max(min(s) for s in starts)
    return (newest[0].year, newest[0].month), day


def shift(period: tuple[int, int], months: int) -> tuple[int, int]:
    index = period[0] * 12 + period[1] - 1 + months
    return index // 12, index % 12 + 1


def percent(levels: dict[tuple[int, int], float | None], end: tuple[int, int], months: int) -> float | None:
    a, b = levels.get(end), levels.get(shift(end, -months))
    return round((a / b - 1) * 100, 1) + 0.0 if a and b else None  # + 0.0：不要顯示成 -0.0%


def need(value: float | None, name: str) -> float:
    if value is None:
        raise RuntimeError(f"缺{name}")
    return value


def period_line(period: tuple[int, int]) -> str:
    prior = previous_period(*period)
    return f"**資料月份**　{period[0]}/{period[1]:02d}｜前期 {prior[0]}/{prior[1]:02d}"


def gdp_text(period: tuple[int, int], day: date, growth: dict, vintages: int) -> str:
    from macro_result_display import comparison
    year, quarter = period[0], (period[1] + 2) // 3
    prior = shift(period, -3)
    months_after = (day.year * 12 + day.month) - (year * 12 + quarter * 3)
    # 版本名稱要「第幾個版本」和「季後第幾個月」對得上才寫，對不上就不寫。
    names = {1: "初估", 2: "第二次估計", 3: "第三次估計"}
    version = f"（{names[vintages]}）" if vintages in names and vintages == months_after else ""
    return "\n\n".join((
        f"**資料季度**　{year}年第{quarter}季{version}",
        comparison("實質GDP年化季增率", need(growth.get(period), "GDP 本季"), growth.get(prior), signed=True,
                   current_period=f"{year}年第{quarter}季", previous_period=f"{prior[0]}年第{(prior[1] + 2) // 3}季"),
        "季增年率：與上一季比較後換算成年率，並非全年成長率。前值採本次公布當天的版本。"))


def fields(key: str, period: tuple[int, int], day: date, series: list[Rows]) -> dict[str, Any]:
    """把數列換成結果卡要用的欄位；CPI／PPI／非農／JOLTS 沿用原本的組字程式。"""
    from macro_result_display import comparison
    views = [on_day(rows, day) for rows in series]
    levels = [{p: number(row) for p, row in view.items()} for view in views]
    prior, reference = previous_period(*period), f"{period[0]}-M{period[1]:02d}"
    if key in {"cpi", "ppi"}:
        rows = [[{"year": str(p[0]), "period": f"M{p[1]:02d}", "value": "-" if row["value"] == "." else row["value"]}
                 for p, row in view.items()] for view in views]
        metrics = index_metrics(rows[0], rows[1], reference)
        if not metrics or (metrics["annual"] is None and not metrics["annual_official_missing"]):
            raise RuntimeError("月增或年增算不出來")
        return {"reference_period": reference, "price_metrics": metrics,
                **({"cpi_metrics": metrics} if key == "cpi" else {})}
    if key == "jobs":
        payroll, rate = levels
        def added(p: tuple[int, int]) -> float | None:
            a, b = payroll.get(p), payroll.get(previous_period(*p))
            return (a - b) * 1000 if a and b else None
        return {"reference_period": reference, "jobs_metrics": {
            "payroll": need(added(period), "非農新增"), "unemployment": need(rate.get(period), "失業率"),
            "previous_payroll": added(prior), "previous_unemployment": rate.get(prior)}}
    if key == "jolts":
        current, previous = need(levels[0].get(period), "職位空缺"), levels[0].get(prior)
        return {"reference_period": reference, "summary": f"Job openings were {current / 1000:.3f} million."
                + (f" previous value {previous / 1000:.3f} million." if previous else "")}
    if key == "gdp":
        vintages = len({row["start"] for rows in series for row in rows if (row["week"].year, row["week"].month) == period})
        return {"fred_text": gdp_text(period, day, levels[0], vintages)}
    lines = [period_line(period)]
    if key == "pce":
        for months, word in ((1, "月增率"), (12, "年增率")):
            for name, level in (("PCE", levels[0]), ("核心PCE", levels[1])):
                lines.append(comparison(name + word, need(percent(level, period, months), name + word),
                                        percent(level, prior, months), signed=True))
        lines.append("月增比上月；年增比去年同月，均非年化。由指數換算，四捨五入可能和官方公告差 0.1。")
    else:
        label = {"retail": "零售銷售月增率（季調）", "durable": "耐久財新訂單月增率（季調、未扣除價格變動）",
                 "industrial": "工業生產月增率（季調）"}[key]
        lines.append(comparison(label, need(percent(levels[0], period, 1), label), percent(levels[0], prior, 1), signed=True))
        if key == "industrial":
            lines.append(f"**產能利用率**　{need(levels[1].get(period), '產能利用率'):.1f}%")
        lines.append("前值採本次公布當天的版本。")
    return {"fred_text": "\n\n".join(lines)}


def build(key: str, series: list[Rows], now: datetime) -> dict[str, Any] | None:
    found = release_day(key, series)
    if not found:
        return None
    period, day = found
    hour, minute = SPECS[key]["time"]
    published = datetime(day.year, day.month, day.day, hour, minute, tzinfo=NY).astimezone(timezone.utc)
    if not GRACE <= now - published <= WINDOW:
        return None
    # 資料期太舊或還沒結束，代表數列對不上，不當成新公布（季資料的期初是季初）。
    age = (day - date(period[0], period[1], 1)).days
    if not (110 <= age <= 220 if key == "gdp" else 28 <= age <= 110):
        raise RuntimeError(f"資料期 {period[0]}/{period[1]:02d} 與公布日 {day} 對不上")
    return {"period": period, "published": published, **fields(key, period, day, series)}


def note(key: str) -> str:
    links = "、".join(f"[{s}](https://fred.stlouisfed.org/series/{s})" for s in SPECS[key]["series"])
    return (f"FRED 數列：{links}\n原來源這次沒有取得結果，改用 FRED 轉載的同一份官方數據。\n"
            "This product uses the FRED® API but is not endorsed or certified by the "
            f"Federal Reserve Bank of St. Louis.（[使用條款]({claims_fred.TERMS_URL})）")


def due(key: str, now: datetime, state: dict[str, Any], calendar: list[dict[str, Any]]) -> bool:
    sent = state.get("sent") or {}
    today = now.astimezone(TAIPEI).date()
    if any(f"release-event:{key}:{today - timedelta(days=back)}" in sent for back in range(RECENT_DAYS)):
        return False
    if any(event["rule"]["key"] == key and GRACE <= now - event["time"] <= WINDOW for event in calendar):
        return True
    # 行事曆漏列時的保底：平日約一小時查一次。
    if now.astimezone(NY).weekday() > 4:
        return False
    try:
        return now - datetime.fromisoformat((state.get("fred_checked") or {})[key]) >= IDLE_POLL
    except (KeyError, ValueError, TypeError):
        return True


def fetch(now: datetime, state: dict[str, Any], calendar: list[dict[str, Any]],
          rules: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """回傳（備援結果, 錯誤）。沒有金鑰就完全不連線。"""
    items, errors = [], []
    if not claims_fred.configured():
        return items, errors
    for key, spec in SPECS.items():
        if not due(key, now, state, calendar):
            continue
        state.setdefault("fred_checked", {})[key] = now.isoformat()
        try:
            series = []
            for name in spec["series"]:
                series.append(claims_fred.raw_rows(name, now, spec.get("vintage_days", VINTAGE_DAYS), observed_days=500))
            data = build(key, series, now)
        except Exception as exc:
            errors.append(f"FRED {key} 備援：{exc if isinstance(exc, RuntimeError) else type(exc).__name__}")
            continue
        if data:
            rule = next(r for r in rules if r["key"] == key)
            period = data.pop("period")
            items.append({"id": f"fred-{key}-{period[0]}-{period[1]:02d}-{data['published']:%Y%m%d}", "title": rule["name"],
                          "summary": "", "url": f"https://fred.stlouisfed.org/series/{spec['series'][0]}",
                          "time_label": "官方公布時間", "rule": rule, "source_note": note(key), **data})
    return items, errors


def is_fred(item: dict[str, Any]) -> bool:
    return str(item.get("id", "")).startswith("fred-")


def mark_sent(item: dict[str, Any], sent: dict[str, str], now: datetime) -> None:
    if is_fred(item):
        sent[f"fred-event:{item['rule']['key']}"] = now.date().isoformat()
        if item.get("reference_period"):
            sent[f"fred-ref:{item['rule']['key']}:{item['reference_period']}"] = now.date().isoformat()


def already_covered(item: dict[str, Any], sent: dict[str, str]) -> bool:
    """備援已發過之後，原來源才恢復：同一次公布不再發第二張。"""
    if is_fred(item):
        return False
    key = item["rule"]["key"]
    if item.get("reference_period") and f"fred-ref:{key}:{item['reference_period']}" in sent:
        return True
    try:
        gap = date.fromisoformat(sent[f"fred-event:{key}"]) - item["published"].astimezone(timezone.utc).date()
    except (KeyError, ValueError):
        return False
    # BLS API 的 published 是發現時間，不是公布時間，只能靠上面的資料月份判斷。
    return not re.match(r"bls-api-", item["id"]) and timedelta(0) <= gap <= timedelta(days=4)
