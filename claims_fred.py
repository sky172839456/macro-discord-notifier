"""初領失業金備援：勞工部 PDF 讀不到時，改讀 FRED 官方 API 的同一份數列。

2026-12-22 本人選「加備援」。12/17 起勞工部網站對機器回 HTTPError，初領卡漏發。
只用 FRED 公開文件寫明的 API 和本人申請的金鑰（FRED_API_KEY）；沒有金鑰就不啟用。
金鑰在網址參數裡，所以錯誤訊息只留類型與狀態碼，不印網址。
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
TAIPEI = ZoneInfo("Asia/Taipei")
API = "https://api.stlouisfed.org/fred/series/observations"
SERIES_URL = "https://fred.stlouisfed.org/series/ICSA"
TERMS_URL = "https://fred.stlouisfed.org/docs/api/terms_of_use.html"
WINDOW = timedelta(hours=48)  # 跟 notifier.RELEASE_BACKFILL_MINUTES 同一個補發期限
LOOKBACK_DAYS = 28
SOURCE_NOTE = (f"[FRED｜初領失業金（ICSA）]({SERIES_URL})\n"
               "勞工部原始檔這次讀不到，改用 FRED 轉載的同一份勞工部數據。\n"
               "This product uses the FRED® API but is not endorsed or certified by the "
               f"Federal Reserve Bank of St. Louis.（[使用條款]({TERMS_URL})）")


def configured() -> bool:
    return bool(os.environ.get("FRED_API_KEY", "").strip())


def due(now: datetime, state: dict[str, Any]) -> bool:
    """只在週三、週四公布後的 48 小時內查，而且本次還沒發過。"""
    local = now.astimezone(NY)
    if local.weekday() not in {2, 3, 4, 5}:
        return False
    sent = state.get("sent") or {}
    today = now.astimezone(TAIPEI).date()
    return not any(f"release-event:claims:{today - timedelta(days=back)}" in sent for back in range(4))


def raw_rows(series: str, now: datetime, vintage_days: int, observed_days: int) -> list[dict[str, Any]]:
    """含修正版本的原始數列；value 保留字串，"." 代表官方沒有發布那一期。macro_fred 共用。"""
    today = now.astimezone(NY).date()
    query = urlencode({"series_id": series, "api_key": os.environ["FRED_API_KEY"].strip(), "file_type": "json",
                       "observation_start": (today - timedelta(days=observed_days)).isoformat(),
                       "realtime_start": (today - timedelta(days=vintage_days)).isoformat(),
                       "realtime_end": "9999-12-31"})
    try:
        request = Request(f"{API}?{query}", headers={"User-Agent": "macro-discord-notifier/2.0"})
        with urlopen(request, timeout=20) as response:
            rows = json.loads(response.read().decode("utf-8"))["observations"]
        return [{"week": date.fromisoformat(row["date"]), "value": row["value"],
                 "start": date.fromisoformat(row["realtime_start"]),
                 "end": date.fromisoformat(row["realtime_end"])} for row in rows]
    except HTTPError as exc:
        raise RuntimeError(f"{series} HTTP {exc.code}") from None
    except Exception as exc:
        raise RuntimeError(f"{series} {type(exc).__name__}") from None


def observations(series: str, now: datetime) -> list[dict[str, Any]]:
    return [dict(row, value=int(float(row["value"])))
            for row in raw_rows(series, now, LOOKBACK_DAYS, LOOKBACK_DAYS) if row["value"] != "."]


def value_on(rows: list[dict[str, Any]], week: date, day: date) -> int | None:
    """某一天當時公布的數字；同一週有修正時，每個版本各有自己的起訖日。"""
    match = [row for row in rows if row["week"] == week and row["start"] <= day <= row["end"]]
    return match[-1]["value"] if match else None


def build(rows: list[dict[str, Any]], average_rows: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    if not rows:
        raise RuntimeError("ICSA 沒有資料")
    week = max(row["week"] for row in rows)
    released = min(row["start"] for row in rows if row["week"] == week)
    published = datetime(released.year, released.month, released.day, 8, 30, tzinfo=NY).astimezone(timezone.utc)
    if not timedelta(0) <= now - published <= WINDOW:
        return None  # 還沒到公布時間，或仍是上一次的資料
    # 正常是週六截止、隔週四公布；遇假日提前到週三。其他日期不當成首次公布。
    if week.weekday() != 5 or (released - week).days not in {4, 5}:
        raise RuntimeError(f"ICSA 公布日對不上：資料週 {week}、首次出現 {released}")
    prior_week = week - timedelta(days=7)
    previous = value_on(rows, prior_week, released)
    if previous is None:
        raise RuntimeError("ICSA 缺前一週數字")
    return {"week": week, "current": value_on(rows, week, released), "previous": previous,
            "original": value_on(rows, prior_week, released - timedelta(days=1)),
            "average": value_on(average_rows, week, released), "published": published}


def fetch(now: datetime, state: dict[str, Any], rule: dict[str, Any]) -> dict[str, Any] | None:
    if not configured() or not due(now, state):
        return None
    rows = observations("ICSA", now)
    if build(rows, [], now) is None:
        return None
    try:
        average_rows = observations("IC4WSA", now)
    except RuntimeError:
        average_rows = []  # 四週平均是附帶資訊，讀不到就不列，不擋主數據
    data = build(rows, average_rows, now)
    return {"id": f"fred-claims-{data['week']:%Y%m%d}", "title": rule["name"], "summary": "",
            "url": SERIES_URL, "published": data["published"], "time_label": "官方公布時間",
            "rule": rule, "claims_data": data, "source_note": SOURCE_NOTE}


def details(data: dict[str, Any]) -> tuple[str, list[str]]:
    """跟 PDF 版同一個版面。"""
    from macro_result_display import comparison
    lines = [f"**資料週次**　截至 {data['week']:%Y/%m/%d}（季調）",
             comparison("初領失業金", data["current"], data["previous"], unit=" 人", decimals=0, change_unit="人")]
    if data["original"] is not None and data["original"] != data["previous"]:
        lines.append(f"**前值修正**　{data['original']:,} → {data['previous']:,} 人")
    if data["average"] is not None:
        lines.append(f"**四週移動平均**　{data['average']:,} 人")
    return "\n\n".join(lines), []
