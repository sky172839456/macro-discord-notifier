"""Free official-source US macro notifier for Discord (standard library only)."""

from __future__ import annotations
from sender_identity import sender_name
import slim_policy

import argparse
import hashlib
import html
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from config import BLS_CALENDAR_URL, DAY_BEFORE_MINUTES, EVENT_RULES, MARKET_INTERPRETATIONS, OFFICIAL_FEEDS, PRE_ALERT_MINUTES, PRE_ALERT_WINDOW_MINUTES, TAIPEI_ZONE
from notification_format import apply_delivery_format
import fed_speech_policy

STATE_FILE = Path(os.getenv("STATE_FILE", ".state/notified.json"))
RELEASE_BACKFILL_MINUTES = 48 * 60
NY = ZoneInfo("America/New_York")
TAIPEI = ZoneInfo(TAIPEI_ZONE)
BLS_API_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
BLS_HTML_SCHEDULES = {
    "cpi": "https://www.bls.gov/schedule/news_release/cpi.htm",
    "ppi": "https://www.bls.gov/schedule/news_release/ppi.htm",
    "jobs": "https://www.bls.gov/schedule/news_release/empsit.htm",
    "jolts": "https://www.bls.gov/schedule/news_release/jolts.htm",
}
BLS_SCHEDULE_SNAPSHOT = Path(__file__).resolve().parent / "data" / "bls_schedule_2026.json"
BLS_API_GROUPS = {
    "cpi": ("CUSR0000SA0", "CUUR0000SA0"),
    "ppi": ("WPSFD4", "WPUFD4"),
    "jobs": ("CES0000000001", "LNS14000000"),
    "jolts": ("JTS000000000000000JOL",),
}
PUBLIC_CALENDARS = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
)
OFFICIAL_PAGE_RELEASES = (
    ("retail", "CENSUS", "https://www.census.gov/retail/sales.html", "advance monthly sales for retail and food services"),
    ("durable", "CENSUS", "https://www.census.gov/manufacturing/m3/adv/current/index.html", "monthly advance report on durable goods"),
    ("gdp", "BEA", "https://www.bea.gov/data/gdp/gross-domestic-product", "real gross domestic product"),
    ("industrial", "FED", "https://www.federalreserve.gov/releases/g17/current/default.htm", "release date:"),
)
EXTENDED_CALENDARS = {
    "BEA": "https://www.bea.gov/news/schedule/full",
    "CENSUS": "https://www.census.gov/economic-indicators/calendar-listview.html",
    "FED": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
}
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/calendar, text/html;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Referer": "https://www.bls.gov/",
}


def source_headers(url: str) -> dict[str, str]:
    """Do not send the BLS navigation referrer to Census publications.

    The official Census retail URL returns 404 with that header while the same
    public URL serves the dated release without it. Other providers keep their
    existing headers. This is not a proxy, identity or access-control fallback.
    """
    headers = dict(HTTP_HEADERS)
    host = (urlparse(url).hostname or '').lower()
    if host == 'census.gov' or host.endswith('.census.gov'):
        headers.pop('Referer', None)
    return headers


def http_text(url: str, attempts: int = 3) -> str:
    """Read an official source with browser-like headers and bounded retries."""
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            request = Request(url, headers=source_headers(url))
            with urlopen(request, timeout=30) as response:
                return response.read().decode(
                    response.headers.get_content_charset() or "utf-8", errors="replace"
                )
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
    assert last_error is not None
    raise last_error


def http_bytes(url: str, attempts: int = 3) -> bytes:
    """Read a binary official source with bounded retries."""
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            request = Request(url, headers=source_headers(url))
            with urlopen(request, timeout=30) as response:
                return response.read()
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
    assert last_error is not None
    raise last_error


def http_json_post(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": HTTP_HEADERS["User-Agent"]},
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def http_json_get(url: str) -> Any:
    return json.loads(http_text(url))


def fetch_bls_api_releases(now: datetime, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Use the official BLS API as a release-feed fallback."""
    series_ids = [series_id for ids in BLS_API_GROUPS.values() for series_id in ids]
    response = http_json_post(
        BLS_API_URL,
        {"seriesid": series_ids, "startyear": str(now.year - 2), "endyear": str(now.year)},
    )
    if response.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError("BLS API request failed: " + "; ".join(response.get("message", [])))

    series = {item["seriesID"]: item.get("data", []) for item in response["Results"]["series"]}
    observations = state.setdefault("bls_api", {})
    releases: list[dict[str, Any]] = []
    for event_key, ids in BLS_API_GROUPS.items():
        datasets = [series.get(series_id, []) for series_id in ids]
        latest = [values[0] for values in datasets if values]
        if len(latest) != len(datasets):
            continue
        reference = f"{latest[0]['year']}-{latest[0]['period']}"
        if event_key in {'cpi', 'ppi', 'jobs'} and any(f"{row['year']}-{row['period']}" != reference for row in latest):
            continue  # Never combine monthly/annual observations from different months.
        price_metrics = None
        if event_key in {'cpi', 'ppi'}:
            from cpi_release import index_metrics
            price_metrics = index_metrics(*datasets, reference)
            if price_metrics is None:
                continue
            month = int(latest[0]['period'][1:])
            previous_year, previous_month = (int(latest[0]['year'])-1, 12) if month == 1 else (int(latest[0]['year']), month-1)
            if not 1 <= month <= 12 or len(datasets[0]) < 2 or (int(datasets[0][1]['year']), datasets[0][1]['period']) != (previous_year, f'M{previous_month:02d}'):
                continue
        if event_key == 'jobs':
            from cpi_release import previous_period
            y, m = int(latest[0]['year']), int(latest[0]['period'][1:])
            if not 1 <= m <= 12:
                continue
            prior = previous_period(y,m)
            import math
            try:
                numeric=[float(row['value']) for rows in datasets for row in rows[:2]]
                if not all(math.isfinite(value) for value in numeric):
                    continue
            except (ValueError,TypeError,KeyError):
                continue
            if any(len(rows)<2 or (int(rows[1]['year']),rows[1]['period']) != (prior[0],f'M{prior[1]:02d}') for rows in datasets):
                continue
        signature = hashlib.sha256(
            "|".join(f"{item['year']}:{item['period']}:{item['value']}" for item in latest).encode()
        ).hexdigest()[:20]
        previous = observations.get(event_key)
        observation = {"reference": reference, "signature": signature}
        if previous is None:
            observations[event_key] = observation
            continue
        if previous.get("signature") == signature:
            continue
        # Mark a release as seen only after it was built; a parse error in one
        # series must neither consume that release nor abort the others.
        before = len(releases)
        try:
            rule = next(rule for rule in EVENT_RULES if rule["key"] == event_key)
            if event_key in {"cpi", "ppi"}:
                monthly, annual = datasets
                monthly_change = (float(monthly[0]["value"]) / float(monthly[1]["value"]) - 1) * 100
                prior_year = next(
                    (item for item in annual if item["period"] == annual[0]["period"]
                     and int(item["year"]) == int(annual[0]["year"]) - 1),
                    None,
                )
                summary = f"The index changed {monthly_change:.1f} percent"
                annual_change = (price_metrics or {}).get("annual")
                # BLS marks uncollected months with "-" (e.g. October 2025); that must
                # drop only the annual figure, never abort every BLS release.
                if prior_year and annual_change is not None:
                    summary += f" and {annual_change:.1f} percent over the last 12 months"
                summary += "."
            elif event_key == "jobs":
                if previous.get("reference") == reference:
                    continue
                payroll_change = float(datasets[0][0]["value"]) - float(datasets[0][1]["value"])
                previous_payroll_change = (
                    float(datasets[0][1]["value"]) - float(datasets[0][2]["value"])
                    if len(datasets[0]) > 2 else None
                )
                summary = f"Payroll employment changed {payroll_change:+.0f} thousand"
                if previous_payroll_change is not None:
                    summary += f"; previous payroll change was {previous_payroll_change:+.0f} thousand"
                summary += f"; unemployment rate was {datasets[1][0]['value']} percent"
                if len(datasets[1]) > 1:
                    summary += f"; previous unemployment rate was {datasets[1][1]['value']} percent"
                summary += "."
            else:
                current = float(datasets[0][0]["value"])
                summary = f"Job openings were {current / 1000:.3f} million."
                prior_period = datasets[0][1] if len(datasets[0]) > 1 else None
                from cpi_release import previous_period
                prior_year, prior_month = previous_period(int(latest[0]["year"]), int(latest[0]["period"][1:]))
                if prior_period and (int(prior_period["year"]), prior_period["period"]) == (prior_year, f"M{prior_month:02d}"):
                    summary += f" previous value {float(prior_period['value']) / 1000:.3f} million."
                # An old-period revision is not a newly published monthly release.
                if previous.get("reference") == reference:
                    continue
            releases.append({
                "id": f"bls-api-{event_key}-{reference}-{signature}",
                "title": rule["name"], "summary": summary, "url": rule["source"],
                "published": now, "rule": rule, 'reference_period': reference,
            })
            if event_key == 'jobs':
                from cpi_release import previous_period
                prior_prior = previous_period(*previous_period(int(latest[0]['year']), int(latest[0]['period'][1:])))
                pp = datasets[0][2] if len(datasets[0])>2 else None
                safe_previous = previous_payroll_change if pp and (int(pp['year']),pp['period']) == (prior_prior[0],f'M{prior_prior[1]:02d}') else None
                releases[-1]['jobs_metrics'] = {'payroll':payroll_change*1000,
                    'unemployment':float(datasets[1][0]['value']),
                    'previous_payroll':safe_previous*1000 if safe_previous is not None else None,
                    'previous_unemployment':float(datasets[1][1]['value'])}
            if event_key in {'cpi', 'ppi'}:
                year = int(latest[0]['year'])
                urls = [f'{BLS_API_URL}{series_id}?startyear={year-2}&endyear={year}' for series_id in ids]
                releases[-1].update(price_metrics=price_metrics, url=urls[1], cpi_source_urls=urls)
                if event_key == 'cpi':
                    releases[-1]['cpi_metrics'] = price_metrics
        except (ValueError, TypeError, KeyError, ZeroDivisionError, IndexError, StopIteration):
            del releases[before:]
            continue
        observations[event_key] = observation
    return releases


def html_to_text(source: str) -> str:
    source = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", source)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", source))).strip()


def fetch_official_page_releases(now: datetime, state: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Detect updates on official pages that do not provide a dependable RSS feed."""
    saved = state.setdefault("official_pages", {})
    releases, ok, errors = [], [], []
    for event_key, provider, url, marker in OFFICIAL_PAGE_RELEASES:
        try:
            text = html_to_text(http_text(url))
            index = text.lower().find(marker)
            if index < 0:
                raise ValueError(f"missing marker: {marker}")
            # Include the date immediately before a newsroom headline.  This
            # lets us reject an old release when changing sources or restoring
            # state instead of treating it as newly published.
            excerpt = text[max(0, index - 100):index + 2200]
            if slim_policy.enabled() and event_key == 'retail' and not re.search(r'[A-Z][a-z]+ \d{1,2}, \d{4}', excerpt):
                raise ValueError('retail official publication date missing')
            if slim_policy.enabled() and event_key in {"durable", "gdp", "industrial"}:
                from macro_result_extensions import publication
                published_at = publication(excerpt, event_key)
                if now < published_at:
                    continue  # Do not baseline a preloaded release before embargo.
            signature = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()[:20]
            previous = saved.get(event_key)
            saved[event_key] = signature
            ok.append(f"{provider} {next(r['name'] for r in EVENT_RULES if r['key'] == event_key)}")
            if previous and previous != signature:
                rule = next(rule for rule in EVENT_RULES if rule["key"] == event_key)
                releases.append({"id": f"page-{event_key}-{signature}", "title": rule["name"],
                                 "summary": excerpt, "url": url,
                                 "published": official_page_published_at(excerpt, event_key, now),
                                 "time_label": "官方公布時間" if re.search(r"[A-Z][a-z]+ \d{1,2}, \d{4}", excerpt) else "機器人發現時間", "rule": rule})
        except Exception as exc:
            errors.append(f"{provider} {event_key}：{type(exc).__name__} / {exc}")
    import claims_fred
    claims_release = None
    try:
        claims_release = fetch_claims_pdf_release(now, state)
        ok.append("DOL 美國初領失業救濟金人數")
        if claims_release:
            releases.append(claims_release)
    except Exception as exc:
        note = "" if claims_fred.configured() else "；FRED 備援金鑰未設定"
        errors.append(f"DOL claims：{type(exc).__name__} / {exc}{note}")
    # 2026-12-22 本人選加備援：PDF 沒給出新結果時（讀不到，或只讀到上週那份）才查 FRED。
    # 不動 official_pages，PDF 恢復後照原本的 release-event 去重，不會重發。
    if claims_release is None:
        try:
            backup = claims_fred.fetch(now, state, next(r for r in EVENT_RULES if r["key"] == "claims"))
            if backup:
                releases.append(backup)
                ok.append("FRED 初領失業金備援")
        except Exception as exc:
            errors.append(f"FRED 初領備援：{exc}")
    return releases, ok, errors


def claims_pdf_url(release_date: datetime) -> str:
    return f"https://oui.doleta.gov/press/{release_date:%Y}/{release_date:%m%d%y}.pdf"


def latest_claims_pdf(now: datetime) -> tuple[datetime, str, bytes]:
    """Locate the newest official weekly-claims PDF, including holiday Wednesdays."""
    local_date = now.astimezone(NY).date()
    errors: list[str] = []
    for days_back in range(0, 14):
        candidate_date = local_date - timedelta(days=days_back)
        if candidate_date.weekday() not in {2, 3}:
            continue
        candidate = datetime.combine(candidate_date, datetime.min.time(), tzinfo=NY)
        url = claims_pdf_url(candidate)
        try:
            payload = http_bytes(url, attempts=1)
            if payload.startswith(b"%PDF"):
                return candidate, url, payload
        except Exception as exc:
            errors.append(f"{candidate_date:%Y-%m-%d}: {type(exc).__name__}")
    raise RuntimeError("latest official PDF unavailable; " + ", ".join(errors[-4:]))


def fetch_claims_pdf_release(now: datetime, state: dict[str, Any]) -> dict[str, Any] | None:
    """Detect and parse the official DOL weekly-claims PDF without using blocked dol.gov pages."""
    release_date, url, payload = latest_claims_pdf(now)
    reader = PdfReader(io.BytesIO(payload))
    summary = "\n".join((page.extract_text() or "") for page in reader.pages[:3])
    if "UNEMPLOYMENT INSURANCE WEEKLY CLAIMS" not in summary.upper():
        raise ValueError("weekly claims marker missing from official PDF")
    signature = hashlib.sha256(payload).hexdigest()[:20]
    saved = state.setdefault("official_pages", {})
    previous = saved.get("claims")
    published = release_date.replace(hour=8, minute=30).astimezone(timezone.utc)
    if now < published:
        # A file can be uploaded shortly before the embargo time.  Do not
        # baseline it early or the official release would be missed at 08:30 ET.
        return None
    saved["claims"] = signature
    if previous is None or previous == signature:
        return None
    rule = next(rule for rule in EVENT_RULES if rule["key"] == "claims")
    return {
        "id": f"pdf-claims-{release_date:%Y%m%d}-{signature}",
        "title": rule["name"],
        "summary": summary,
        "url": url,
        "published": published,
        "time_label": "官方公布時間",
        "rule": rule,
    }


def official_page_published_at(excerpt: str, event_key: str, now: datetime) -> datetime:
    """Recover an official release time from a dated listing page."""
    if event_key in {"durable", "gdp", "industrial"}:
        from macro_result_extensions import publication
        return publication(excerpt, event_key)
    if event_key not in {"claims", "retail"}:
        return now
    match = re.search(
        r"(January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+\d{1,2},\s+\d{4}",
        excerpt,
        re.I,
    )
    if not match:
        return now
    release_date = datetime.strptime(match.group(0).title(), "%B %d, %Y")
    return release_date.replace(hour=8, minute=30, tzinfo=NY).astimezone(timezone.utc)


def fetch_public_calendar() -> tuple[list[dict[str, Any]], bool]:
    events, succeeded = [], False
    aliases = {
        # 2026-12-15 總整理：BLS 行事曆對機器回 403、內建快照過期時，12/10 CPI 只剩這個備援來源，
        # 但它寫「CPI m/m」「PPI m/m」，沒有這兩個別名就整個漏掉（下週行事曆早就有，兩邊對齊）。
        "cpi": "consumer price index", "ppi": "producer price index",
        "core pce": "personal consumption expenditures", "pce price": "personal consumption expenditures",
        "jobless claims": "initial jobless claims", "unemployment claims": "initial jobless claims", "jolts": "jolts",
        "retail sales": "retail sales", "durable goods": "durable goods",
        "non-farm": "employment situation", "unemployment rate": "employment situation",
        "advance gdp": "gross domestic product", "fomc": "monetary policy statement fomc",
    }
    for url in PUBLIC_CALENDARS:
        try:
            payload = http_json_get(url)
            succeeded = True
        except Exception:
            continue
        for item in payload if isinstance(payload, list) else []:
            if str(item.get("country", "")).upper() != "USD":
                continue
            title = str(item.get("title", ""))
            lower = title.lower()
            if "fomc" in lower and any(word in lower for word in ("speaks", "speech", "member")):
                expanded = title + " governor speech"
            else:
                expanded = title + " " + " ".join(value for key, value in aliases.items() if key in lower)
            rule = classify(expanded)
            if not rule:
                continue
            try:
                event_time = datetime.fromisoformat(str(item["date"]).replace("Z", "+00:00"))
                if event_time.tzinfo is None:
                    event_time = event_time.replace(tzinfo=NY)
            except (KeyError, ValueError):
                continue
            events.append({"id": hashlib.sha256(f"{title}|{event_time.isoformat()}".encode()).hexdigest(),
                           "title": title, "time": event_time.astimezone(timezone.utc), "rule": rule,
                           "calendar_source": "公開行事曆輔助"})
    return events, succeeded


def merge_calendar_events(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged, seen = [], {}
    for event in sorted((item for group in groups for item in group), key=lambda item: item["time"]):
        speech = event['rule']['key'] in {'powell', 'fed_official', 'fed_chair_policy'}
        key = (event["rule"]["key"], event["time"].replace(second=0, microsecond=0),
               event.get('speaker') or event.get('title', '') if speech else '')
        if key not in seen:
            seen[key] = len(merged)
            merged.append(event)
        elif event.get('reference_period') and not merged[seen[key]].get('reference_period'):
            # Keep the official schedule's data month even when another source
            # listed the same release first (2026-11-20, retail cross-check).
            merged[seen[key]] = dict(merged[seen[key]], reference_period=event['reference_period'])
    return merged


def _ny_schedule_time(month_day: str, clock: str, meridiem: str, year: int) -> datetime:
    value = f"{month_day.replace('.', '')} {year} {clock} {meridiem}"
    try:
        parsed = datetime.strptime(value, "%B %d %Y %I:%M %p")
    except ValueError:
        parsed = datetime.strptime(value, "%b %d %Y %I:%M %p")
    return parsed.replace(tzinfo=NY).astimezone(timezone.utc)


def fetch_extended_calendar(now: datetime) -> tuple[list[dict[str, Any]], list[tuple[str, bool, str]]]:
    """Read longer-horizon official schedules missing from the BLS calendar."""
    events: list[dict[str, Any]] = []
    statuses: list[tuple[str, bool, str]] = []
    year = now.astimezone(NY).year

    try:
        source = html_to_text(http_text(EXTENDED_CALENDARS["BEA"]))
        dates = list(re.finditer(r"\b([A-Z][a-z]+ \d{1,2}) (\d{1,2}:\d{2}) (AM|PM)\b", source))
        count = 0
        for index, match in enumerate(dates):
            title = source[match.end():dates[index + 1].start() if index + 1 < len(dates) else match.end() + 300]
            if re.search(r"\bPersonal Income and Outlays,", title, re.I):
                rule = next(rule for rule in EVENT_RULES if rule["key"] == "pce")
            elif re.search(r"\b(?:GDP \(|Gross Domestic Product,)", title, re.I):
                rule = next(rule for rule in EVENT_RULES if rule["key"] == "gdp")
            else:
                rule = None
            if rule:
                event_time = _ny_schedule_time(*match.groups(), year)
                events.append({"id": f"bea-{rule['key']}-{event_time.isoformat()}", "title": title[:160],
                               "time": event_time, "rule": rule, "calendar_source": "BEA 官方排程"})
                count += 1
        statuses.append(("BEA 官方排程", True, f"{count} 個 PCE／GDP 事件"))
    except Exception as exc:
        statuses.append(("BEA 官方排程", False, f"{type(exc).__name__} / {exc}"))

    try:
        from macro_calendar import census_calendar
        census_events, detail = census_calendar(now, http_text, html_to_text)
        events.extend(census_events)
        statuses.append(("Census 官方排程", True, detail))
    except Exception as exc:
        statuses.append(("Census 官方排程", False, f"{type(exc).__name__} / {exc}"))

    try:
        source = html_to_text(http_text(EXTENDED_CALENDARS["FED"]))
        block_match = re.search(rf"{year} FOMC Meetings(.*?)(?:{year - 1} FOMC Meetings|$)", source, re.I)
        if not block_match:
            raise ValueError(f"missing {year} FOMC section")
        block = re.sub(r"\(Released [A-Z][a-z]+ \d{1,2}, \d{4}\)", "", block_match.group(1))
        rule = next(rule for rule in EVENT_RULES if rule["key"] == "fomc")
        count = 0
        for match in re.finditer(r"([A-Z][a-z]+)\s+(\d{1,2})(?:-(\d{1,2}))?\*?", block):
            day = match.group(3) or match.group(2)
            event_time = datetime.strptime(f"{match.group(1)} {day} {year} 14:00", "%B %d %Y %H:%M").replace(tzinfo=NY).astimezone(timezone.utc)
            events.append({"id": f"fed-fomc-{event_time.isoformat()}", "title": "FOMC monetary policy statement",
                           "time": event_time, "rule": rule, "calendar_source": "Federal Reserve 官方排程"})
            count += 1
        statuses.append(("Federal Reserve FOMC 排程", True, f"{count} 場會議"))
    except Exception as exc:
        statuses.append(("Federal Reserve FOMC 排程", False, f"{type(exc).__name__} / {exc}"))
    try:
        from macro_calendar import industrial_calendar
        industrial = industrial_calendar(now, http_text, html_to_text)
        events.extend(industrial)
        statuses.append(("Fed 工業生產排程", True, f"{len(industrial)}個月度事件；年度修訂另列不混用"))
    except Exception as exc:
        statuses.append(("Fed 工業生產排程", False, f"{type(exc).__name__} / {exc}"))
    return events, statuses


def classify(text: str) -> dict[str, Any] | None:
    value = text.lower()
    # ADP私人就業調查不是BLS非農／失業率；公開行事曆展開別名後仍須區分。
    # 既有範圍只追蹤官方BLS結果，不為ADP假接BLS來源或新增未授權產品。
    if re.search(r"\b(?:adp|automatic data processing)\b", value) and re.search(r"\b(?:non[-\s]?farm|employment|payrolls?|jobs)\b", value):
        return None
    # FOMC 官員發言不可被寬鬆的「fomc」關鍵字當成利率決議。
    if re.search(r"\b(speaks?|speech|remarks|member|press conference|testimony|testifies)\b", value) and re.search(r"\b(fomc|governor|chair|fed)\b", value):
        key = "powell" if "powell" in value else "fed_official"
        return next(rule for rule in EVENT_RULES if rule["key"] == key)
    for rule in EVENT_RULES:
        if any(keyword in value for keyword in rule["keywords"]):
            return rule
    return None


def unfold_ics(source: str) -> list[str]:
    lines: list[str] = []
    for line in source.replace("\r\n", "\n").split("\n"):
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def parse_ics_datetime(value: str) -> datetime:
    value = value.strip()
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=NY).astimezone(timezone.utc)


def parse_bls_calendar(source: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current: dict[str, str] | None = None
    for line in unfold_ics(source):
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            summary = current.get("SUMMARY", "")
            rule = classify(summary)
            if rule and "DTSTART" in current:
                events.append({"id": current.get("UID", summary + current["DTSTART"]), "title": summary,
                               "time": parse_ics_datetime(current["DTSTART"]), "rule": rule})
            current = None
        elif current is not None and ":" in line:
            key, value = line.split(":", 1)
            current[key.split(";", 1)[0]] = value.replace("\\,", ",")
    return events


def fetch_bls_html_calendar(now: datetime) -> list[dict[str, Any]]:
    """Read BLS release-specific HTML schedules when the ICS endpoint is blocked."""
    events: list[dict[str, Any]] = []
    year = now.astimezone(NY).year
    pattern = re.compile(r"\b([A-Z][a-z]+ \d{1,2})\s+(\d{1,2}:\d{2})\s+(AM|PM)\b")
    for event_key, url in BLS_HTML_SCHEDULES.items():
        rule = next(rule for rule in EVENT_RULES if rule["key"] == event_key)
        source = html_to_text(http_text(url))
        explicit = list(re.finditer(r'\b([A-Z][a-z]+\.? \d{1,2}),?\s+(20\d{2})\s+(\d{1,2}:\d{2})\s+(AM|PM)\b', source))
        matches = explicit or list(pattern.finditer(source))
        if not matches:
            raise ValueError(f"missing schedule rows for {event_key}")
        for match in matches:
            if explicit:
                month_day, release_year, clock, meridiem = match.groups()
                event_time = _ny_schedule_time(month_day, clock, meridiem, int(release_year))
            else:
                event_time = _ny_schedule_time(*match.groups(), year)
            events.append({
                "id": f"bls-html-{event_key}-{event_time.isoformat()}",
                "title": rule["name"],
                "time": event_time,
                "rule": rule,
                "calendar_source": "BLS 官方 HTML 排程",
            })
    return events


def load_bls_schedule_snapshot() -> tuple[list[dict[str, Any]], str]:
    """Load a locally bundled snapshot transcribed from official BLS schedules."""
    payload = json.loads(BLS_SCHEDULE_SNAPSHOT.read_text(encoding="utf-8"))
    events: list[dict[str, Any]] = []
    for item in payload["events"]:
        rule = next(rule for rule in EVENT_RULES if rule["key"] == item["key"])
        event_time = datetime.strptime(
            f"{item['date']} {item['time']}", "%Y-%m-%d %H:%M"
        ).replace(tzinfo=NY).astimezone(timezone.utc)
        events.append({
            "id": f"bls-snapshot-{item['key']}-{item['date']}-{item['time']}",
            "title": rule["name"],
            "time": event_time,
            "rule": rule,
            "calendar_source": "BLS 官方年度排程快照",
        })
    return events, str(payload["verified_at"])


def supplement_dynamic_bls_calendar(
    dynamic: list[dict[str, Any]], snapshot: list[dict[str, Any]], now: datetime
) -> list[dict[str, Any]]:
    """Use snapshots only for BLS series that have no current dynamic schedule."""
    bls_keys = set(BLS_HTML_SCHEDULES)
    confirmed = {
        event["rule"]["key"] for event in dynamic
        if event["rule"]["key"] in bls_keys and event["time"] >= now
    }
    fallback = [event for event in snapshot if event["rule"]["key"] not in confirmed]
    return merge_calendar_events(dynamic, fallback)


def validated_bls_snapshot(now):
    """An old bundled schedule is not current evidence; never silently renew its date."""
    events, verified_at = load_bls_schedule_snapshot()
    verified = datetime.strptime(verified_at, '%Y-%m-%d').date()
    # Verification dates are recorded by the Taipei maintenance session;
    # event times remain America/New_York, including DST.
    age = (now.astimezone(TAIPEI).date() - verified).days
    if not 0 <= age <= 31:
        raise ValueError(f'年度排程快照核對日{verified_at}，距今{age}天，超過31天有效期；未採用過期排程')
    return events, verified_at


def element_text(node: ElementTree.Element | None) -> str:
    if node is None:
        return ""
    return re.sub(r"\s+", " ", html.unescape("".join(node.itertext()))).strip()


def parse_feed(source: str, base_url: str, provider: str) -> list[dict[str, Any]]:
    root = ElementTree.fromstring(source)
    entries = root.findall(".//item")
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
    results = []
    for entry in entries[:20]:
        title = element_text(entry.find("title")) or element_text(entry.find("{http://www.w3.org/2005/Atom}title"))
        description = element_text(entry.find("description")) or element_text(entry.find("{http://www.w3.org/2005/Atom}summary"))
        rule = classify(f"{title} {description}")
        if not rule or (rule["key"] in {"powell", "fed_official"} and provider != "FED_SPEECH"):
            continue
        if rule["key"] == "gdp":
            from macro_result_extensions import gdp_release_title
            if not gdp_release_title(title):
                continue  # A GDP share in another release is not the quarterly GDP result.
        link_node = entry.find("link")
        if link_node is None:
            link_node = entry.find("{http://www.w3.org/2005/Atom}link")
        link = (link_node.get("href") if link_node is not None else None) or element_text(link_node)
        date_text = element_text(entry.find("pubDate")) or element_text(entry.find("{http://www.w3.org/2005/Atom}updated"))
        try:
            published = parsedate_to_datetime(date_text).astimezone(timezone.utc) if "," in date_text else datetime.fromisoformat(date_text.replace("Z", "+00:00")).astimezone(timezone.utc)
        except (ValueError, TypeError):
            continue
        identifier = hashlib.sha256(f"{provider}|{title}|{link}|{date_text}".encode()).hexdigest()[:24]
        results.append({"id": identifier, "title": title, "summary": description, "url": urljoin(base_url, link),
                        "published": published, "rule": rule, "time_label": "來源標示發布時間"})
    return results


def extract_numbers(summary: str) -> str:
    clean = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(summary))).strip()
    matches = re.findall(r"(?:[-+]?\d[\d,.]*\s*(?:percent|%|thousand|million|billion))", clean, flags=re.I)
    if matches:
        return "、".join(matches[:4])
    if clean:
        return f"**官方摘要**　{clean[:700]}{'…' if len(clean) > 700 else ''}"
    return "官方來源本次未提供可直接擷取的摘要；系統將於下一輪重新確認。"


def format_metrics(summary: str, event_key: str) -> str:
    """Add human-readable labels to values extracted from official summaries."""
    clean = re.sub(r"<[^>]+>", " ", html.unescape(summary))
    values = re.findall(r"[-+]?\d[\d,.]*\s*(?:percent|%)", clean, flags=re.I)
    values = [re.sub(r"\s*percent$", "%", value, flags=re.I) for value in values]
    if event_key in {"cpi", "ppi"} and len(values) >= 2:
        # BLS CPI/PPI summary convention lists the monthly change first and
        # the 12-month change second.
        return f"**月增率（MoM）**　{values[0]}\n**年增率（YoY）**　{values[1]}"
    if event_key == "gdp" and values:
        return f"**GDP 年化季增率**　{values[0]}"
    if event_key == "pce" and values:
        labels = ("PCE 月增率", "核心 PCE 月增率", "PCE 年增率", "核心 PCE 年增率")
        return "\n".join(f"**{label}**　{value}" for label, value in zip(labels, values[:4]))
    if event_key == "jobs":
        payroll = re.search(r"payroll employment changed\s+([-+]?\d[\d,.]*)\s+thousand", clean, re.I)
        previous_payroll = re.search(r"previous payroll change was\s+([-+]?\d[\d,.]*)\s+thousand", clean, re.I)
        unemployment = re.search(r"unemployment rate(?: was)?\s+([-+]?\d[\d,.]*)\s+percent", clean, re.I)
        previous_unemployment = re.search(r"previous unemployment rate was\s+([-+]?\d[\d,.]*)\s+percent", clean, re.I)

        def people(match: re.Match[str] | None) -> str:
            if not match:
                return "未提供"
            value = float(match.group(1).replace(",", "")) / 10
            return f"{value:+.1f} 萬人"

        return (
            "**非農新增就業**\n"
            f"實際 `{people(payroll)}`｜預期 `未提供`｜前值 `{people(previous_payroll)}`\n\n"
            "**失業率**\n"
            f"實際 `{unemployment.group(1)}%`｜預期 `未提供`｜"
            f"前值 `{previous_unemployment.group(1) + '%' if previous_unemployment else '未提供'}`"
        )
    if event_key == "jolts":
        amounts = re.findall(r"\d[\d,.]*\s*(?:million|thousand)", clean, flags=re.I)
        labels = ("職位空缺", "前值／聘僱", "離職／其他")
        return "\n".join(f"**{label}**　{value}" for label, value in zip(labels, amounts[:3])) or extract_numbers(summary)
    if event_key == "claims":
        # PDF extraction may wrap words or insert repeated spaces.
        clean = html_to_text(summary)
        claims = re.search(r"initial claims was\s+([\d,]+)", clean, re.I)
        if claims:
            # 2026-12-15：前值／修正／四週平均只讀初領那一段，不讀到後面的連續申請人數。
            clean = clean[claims.start():]
            insured = re.search(r"\binsured\s+unemployment\b", clean, re.I)
            clean = clean[:insured.start()] if insured else clean
            claims = re.search(r"initial claims was\s+([\d,]+)", clean, re.I)
        change = re.search(
            r"(increase|decrease)\s+of\s+([\d,]+)\s+from\s+the\s+previous\s+week(?:'s)?",
            clean,
            re.I,
        )
        revision = re.search(
            r"previous\s+week(?:'s)?\s+level\s+was\s+revised\s+(?:up|down)\s+by\s+[\d,]+\s+"
            r"from\s+([\d,]+)\s+to\s+([\d,]+)",
            clean,
            re.I,
        )
        previous_level = re.search(
            r"previous week(?:'s)? (?:revised|unrevised) level of ([\d,]+)", clean, re.I
        )
        four_week = re.search(r"4\s*-\s*week\s+moving\s+average\s+was\s+([\d,]+)", clean, re.I)
        number = lambda match, group=1: match.group(group).rstrip(",")  # noqa: E731
        lines = [f"**實際值｜初領失業金**　{number(claims)} 人" if claims else ""]
        if revision:
            lines.append(f"**前值修正**　{number(revision)} → {number(revision, 2)} 人")
        elif previous_level:
            lines.append(f"**前週值**　{previous_level.group(1)} 人")
        if change:
            direction = "增加" if change.group(1).lower() == "increase" else "減少"
            lines.append(f"**較前週變化**　{direction} {number(change, 2)} 人")
        if four_week:
            lines.append(f"**四週移動平均**　{number(four_week)} 人")
        return "\n".join(line for line in lines if line) or extract_numbers(summary)
    if event_key in {"retail", "durable"} and values:
        label = "零售銷售月增率" if event_key == "retail" else "耐久財訂單月增率"
        lines = [f"**{label}**　{values[0]}"]
        if len(values) > 1:
            lines.append(f"**前期數值**　{values[1]}")
        return "\n".join(lines)
    return extract_numbers(summary)


def revision_lines(summary: str) -> str | None:
    clean = re.sub(r"\s+", " ", html_to_text(summary))
    sentences = re.split(r"(?<=[.!?])\s+", clean)
    revisions = [sentence for sentence in sentences if re.search(r"revis(?:ed|ion)", sentence, re.I)]
    if not revisions:
        return None
    return "\n".join(f"• {sentence[:300]}" for sentence in revisions[:2])


def send_discord(webhook: str, embed: dict[str, Any], dry_run: bool,
                 channel_key: str = "macro_alerts", *,
                 show_source_status: bool = True) -> None:
    card = apply_delivery_format(embed, channel_key, show_source_status=show_source_status)
    username = "總經系統監控" if channel_key == "bot_log" else "總經數據快訊"
    payload = {"username": sender_name(channel_key), "embeds": [card], "allowed_mentions": {"parse": []}}
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    data = json.dumps(payload).encode("utf-8")
    request = Request(webhook + ("&" if "?" in webhook else "?") + "wait=true", data=data,
                      headers={"Content-Type": "application/json", "User-Agent": "macro-discord-notifier/2.0"}, method="POST")
    with urlopen(request, timeout=30):
        pass


def release_critical_missing(item: dict[str, Any]) -> list[str]:
    """Validate each result's actual subject, measurement and reference period."""
    if not slim_policy.enabled():
        return []
    from macro_result_integrity import details
    return details(item)[1]


def retry_release_sources(state, baselines, event_key):
    """A blocked result must not consume source-change detection on the next scan."""
    for source in ('bls_api', 'official_pages'):
        if event_key in baselines[source]:
            state.setdefault(source, {})[event_key] = baselines[source][event_key]
        else:
            state.setdefault(source, {}).pop(event_key, None)


def deliver_release(webhook: str, item: dict[str, Any], official_time,
                    next_time, now: datetime, dry_run: bool,
                    health_alerts: dict[str, str]) -> bool:
    missing = release_critical_missing(item)
    if missing:
        local = now.astimezone(TAIPEI)
        key = f"release-quality:{item['rule']['key']}:{item['published'].date()}:{local:%Y-%m-%d}"
        log = os.environ.get('DISCORD_LOG_WEBHOOK_URL')
        if log and key not in health_alerts:
            try:
                send_discord(log, {
                    'title': '數據結果暫緩發布｜' + item['rule']['name'],
                    'description': '未送成員公告；主數據確認後再於後續自然掃描嘗試。',
                    'fields': [
                        {'name': '🔎 待核對項目', 'value': item['rule']['name'] + '｜' + '、'.join(missing), 'inline': False},
                        {'name': '官方來源', 'value': item.get('url') or item['rule']['source'], 'inline': False},
                    ],
                    'timestamp': now.isoformat(),
                }, dry_run, 'bot_log', show_source_status=False)
                health_alerts[key] = local.date().isoformat()
            except Exception as exc:
                # Never mark the release delivered if the private log fails.
                print(f"警告：結果品質紀錄送出失敗：{type(exc).__name__}", file=sys.stderr)
        print('暫緩數據結果：' + item['rule']['key'] + '｜' + '、'.join(missing))
        return False
    send_discord(webhook, release_embed(item, official_time, next_time, now), dry_run)
    return True


def pre_embed(event: dict[str, Any], day_before: bool = False, minutes_until: float | None = None) -> dict[str, Any]:
    local = event["time"].astimezone(TAIPEI)
    title = "📆 明日重要事件提醒" if day_before else "⏰ 公布前提醒"
    if day_before:
        description = "將於 24 小時內公布最高重要度總經數據，請提前準備波動與風險管理。"
    else:
        remaining = max(1, round(minutes_until if minutes_until is not None else PRE_ALERT_MINUTES))
        description = f"距離公布約 {remaining} 分鐘\n請留意公布前後的價格波動、流動性與滑價風險。"
    speech = event['rule'].get('key') == 'fed_chair_policy'
    if speech:
        title = '【官員談話】⏰ 政策談話前提醒'
        description = description.replace('公布', '開始') + '\n這是活動提醒，不代表已經發表政策結論。'
    return {"author": {"name": "US MACRO WATCH｜總經數據快訊"},
            "title": f"{title}｜{event['rule']['name']}",
            "description": f"### {description}",
            "color": 0xF1C40F,
            "fields": [{"name": "🗓️ 公布日期", "value": local.strftime("%Y/%m/%d"), "inline": True},
                       {"name": "🕐 台灣時間", "value": local.strftime("%H:%M"), "inline": True},
                       {"name": "🔗 官方來源", "value": event["rule"]["source"], "inline": False}],
            "footer": {"text": "資料來源：官方網站｜僅供資訊參考，不構成投資建議"},
            "timestamp": datetime.now(timezone.utc).isoformat()}


def release_schedule_times(item: dict[str, Any], calendar: list[dict[str, Any]], now: datetime) -> tuple[datetime | None, datetime | None]:
    """Match a detected release to its official scheduled time and the next release."""
    matching = sorted(
        (event["time"] for event in calendar if event["rule"]["key"] == item["rule"]["key"]),
    )
    recent = [value for value in matching if value <= now and now - value <= timedelta(hours=12)]
    future = [value for value in matching if value > now]
    return (recent[-1] if recent else None, future[0] if future else None)


def release_embed(item: dict[str, Any], official_time: datetime | None = None,
                  next_time: datetime | None = None, detected_at: datetime | None = None) -> dict[str, Any]:
    local = (official_time or item["published"]).astimezone(TAIPEI)
    source = item["url"] or item["rule"]["source"]
    if slim_policy.enabled():
        from macro_result_integrity import details as result_details
        numbers, missing = result_details(item)
        if missing:
            numbers = '尚未確認：' + '、'.join(missing)
    else:
        numbers = format_metrics(item["summary"], item["rule"]["key"])
    time_label = "官方排定時間" if official_time else item.get("time_label", "機器人發現時間")
    fields = [
        {"name": f"🕐 本次{time_label}（台灣）", "value": local.strftime("%Y/%m/%d %H:%M"), "inline": True},
        {"name": "📅 下次公布（台灣）", "value": next_time.astimezone(TAIPEI).strftime("%Y/%m/%d %H:%M") if next_time else "待官方確認", "inline": True},
        {"name": "⚡ 快速判讀", "value": MARKET_INTERPRETATIONS.get(item["rule"]["key"], "請綜合市場預期與官方完整內容判讀。"), "inline": False},
    ]
    revisions = revision_lines(item["summary"])
    if slim_policy.enabled() and revisions:
        from notification_quality import has_chinese
        if not has_chinese(revisions):
            revisions = '官方含前值修正資訊；中文修正數值尚未確認，請閱讀原始資料。'
    if revisions:
        fields.append({"name": "🔄 前值與修正資訊", "value": revisions, "inline": False})
    fields.append({"name": "🔗 官方原始資料", "value": source, "inline": False})
    if slim_policy.enabled():
        fields = [f for f in fields if f["name"] not in {"⚡ 快速判讀", "📅 下次公布（台灣）"}]
        numbers = numbers.replace('（MoM）', '').replace('（YoY）', '')
        fields = [f for f in fields if f['name'] != '🔄 前值與修正資訊']
        from macro_result_extensions import KEYS, details as extended_details
        if item['rule']['key'] in KEYS:
            numbers, _ = extended_details(item)
            fields = [f for f in fields if f['name'] != '🔄 前值與修正資訊']
        if item['rule']['key'] == 'retail':
            from macro_results import retail_details
            numbers, _ = retail_details(item)
            fields = [f for f in fields if f['name'] != '🔄 前值與修正資訊']
        if item['rule']['key'] in {'cpi', 'ppi'} or item.get('price_metrics'):
            from cpi_release import details, official_source
            if item['rule']['key'] == 'ppi':
                from macro_results import ppi_details
                numbers, missing = ppi_details(item)
            else:
                numbers, missing = details(item)
            source = official_source(item) if item['rule']['key'] == 'cpi' else source
            urls = item.get('cpi_source_urls') or []
            source_copy = (f'[BLS月資料｜季調]({urls[0]})\n[BLS月資料｜未季調]({urls[1]})'
                           if len(urls) == 2 else source)
            fields = [f for f in fields if f['name'] != '🔗 官方原始資料']
            fields.append({'name': '🔗 官方原始資料', 'value': source_copy, 'inline': False})
            state_copy = ('⚠️ 尚未確認：' + '、'.join(missing) + '\n已確認的數值照常列出。' if missing
                          else '✅ 主數據與口徑完整\n市場預期未納入，與官方數據缺漏分開處理。')
            fields.append({'name': '🩺 資料狀態', 'value': state_copy, 'inline': False})
    if slim_policy.enabled() and item.get('pce_source_urls'):
        fields = [f for f in fields if f['name'] != '🔗 官方原始資料']
        urls=item['pce_source_urls']
        fields.append({'name':'🔗 官方原始資料','value':'\n'.join('[BEA公告]('+url+')' if i==0 else '[本次公告比較表]('+url+')' for i,url in enumerate(urls)),'inline':False})
    if item.get('source_note'):
        for field in fields:
            if field['name'] == '🔗 官方原始資料':
                field['value'] = item['source_note']
    late = False
    if slim_policy.enabled() and detected_at:
        from notification_quality import time_copy
        known_publication = official_time or (item['published'] if item.get('time_label') == '來源標示發布時間' else None)
        if known_publication:
            timing, late = time_copy(known_publication, detected_at, scheduled=bool(official_time))
        else:
            timing = f'🕒 本群發布：{detected_at.astimezone(TAIPEI):%Y/%m/%d %H:%M}\n官方公布時間：未確認；不將本群發布時間當成官方公布時間。'
        fields = [f for f in fields if not f['name'].startswith('🕐 本次')]
        fields.insert(0, {'name': '🕒 公布與發布時間', 'value': timing, 'inline': False})
    return {"author": {"name": "US MACRO WATCH｜總經數據快訊"},
            "title": f"{'【數據公布】⏳ 補發｜' if late else '🔴 '}{item['rule']['name']}｜最新數據",
            "description": f"### 📊 本次公布結果\n{numbers}" + ("" if slim_policy.enabled() else "\n\n> 市場預期值不屬於官方資料；官方未提供時會明確標示「未提供」。"),
            "color": 0xE74C3C,
            "fields": fields,
            "footer": {"text": "官方免費資料｜先看結果，再看解讀｜僅供資訊參考，不構成投資建議"},
            "timestamp": (detected_at or item["published"]).isoformat()}


OVERVIEW_ROWS = (
    (("cpi",), "🔴", "CPI"),
    (("ppi",), "🟠", "PPI"),
    (("pce",), "🔴", "PCE／核心 PCE"),
    (("jobs",), "🔴", "非農就業／失業率"),
    (("jolts",), "🟠", "JOLTS 職位空缺"),
    (("claims",), "🟡", "初領失業金"),
    (("retail",), "🟠", "零售銷售"),
    (("durable",), "🟠", "耐久財訂單"),
    (("gdp",), "🔴", "GDP"),
    (("fomc",), "🔴", "FOMC 利率決議"),
    (("powell", "fed_official"), "🟡", "Powell／聯準會官員談話"),
)


def macro_overview_embed(events: list[dict[str, Any]], now: datetime,
                         calendar_error: str | None = None) -> dict[str, Any]:
    future = [event for event in events if event["time"] >= now]
    lines = []
    for keys, icon, label in OVERVIEW_ROWS:
        matches = [event for event in future if event["rule"]["key"] in keys]
        if matches:
            next_time = min(matches, key=lambda event: event["time"])["time"].astimezone(TAIPEI)
            value = next_time.strftime("%m/%d %H:%M")
            if keys == ("claims",):
                value = f"每週發布，下一次 {value}"
        elif calendar_error:
            value = "來源暫時無法確認"
        elif keys == ("powell", "fed_official"):
            value = "依官方臨時行程更新"
        else:
            value = "待官方確認"
        lines.append(f"{icon} **{label}**｜下次公布：{value}")
    return {
        "author": {"name": "US MACRO WATCH｜監控總覽"},
        "title": "📋 美國總經監控總覽",
        "description": "\n".join(lines),
        "color": 0x5865F2,
        "fields": [
            {"name": "🌏 時區", "value": "Asia/Taipei（台灣時間）", "inline": True},
            {"name": "重要度", "value": "🔴 最高｜🟠 重要｜🟡 追蹤", "inline": True},
        ],
        "footer": {"text": "每週一更新｜時間動態比對行事曆，不使用手動寫死日期"},
        "timestamp": now.isoformat(),
    }


def overview_snapshot(events: list[dict[str, Any]], now: datetime) -> dict[str, str | None]:
    """Store the next known event for every overview row; expired events are ignored."""
    future = [event for event in events if event["time"] >= now]
    snapshot: dict[str, str | None] = {}
    for keys, _, _ in OVERVIEW_ROWS:
        matches = [event for event in future if event["rule"]["key"] in keys]
        snapshot["+".join(keys)] = min(matches, key=lambda event: event["time"])["time"].isoformat() if matches else None
    return snapshot


def overview_update_embed(changes: list[tuple[tuple[str, ...], str, str, str | None]], now: datetime) -> dict[str, Any]:
    lines = []
    for _, icon, label, value in changes:
        local = datetime.fromisoformat(value).astimezone(TAIPEI) if value else None
        display = local.strftime("%m/%d %H:%M") if local else "待官方確認"
        lines.append(f"{icon} **{label}**｜下次公布：{display}")
    return {
        "author": {"name": "US MACRO WATCH｜監控總覽"},
        "title": "📅 下次公布時間更新",
        "description": "\n".join(lines),
        "color": 0x3498DB,
        "fields": [{"name": "🌏 時區", "value": "Asia/Taipei（台灣時間）", "inline": True}],
        "footer": {"text": "只在待確認變成已確認、官方改期或下一場事件出現時通知"},
        "timestamp": now.isoformat(),
    }


def daily_embed(events: list[dict[str, Any]], now: datetime, calendar_error: str | None = None) -> dict[str, Any]:
    if slim_policy.enabled():
        return slim_policy.calendar_card(events, now, calendar_error)
    local = now.astimezone(TAIPEI)
    end = now + timedelta(days=3)
    upcoming = [event for event in events if now <= event["time"] < end]
    lines = [f"`{event['time'].astimezone(TAIPEI):%m/%d %H:%M}`　**{event['rule']['name']}**\n└ {event['rule']['source']}"
             for event in sorted(upcoming, key=lambda event: event["time"])]
    description = "\n\n".join(lines) if lines else "✅ 未來三日暫無已確認的重要事件。"
    color = 0x3498DB
    if calendar_error:
        description = "⚠️ 官方與輔助行事曆目前皆無法讀取，暫時無法確認未來三日事件；系統將於下次排程自動重試。"
        color = 0xF1C40F
    return {"author": {"name": "US MACRO WATCH｜每日行事曆"},
            "title": f"🗓️ 未來三日重要事件｜{local:%Y/%m/%d}",
            "description": description,
            "color": color,
            "fields": [{"name": "🌏 時區", "value": "Asia/Taipei（台灣時間）", "inline": True}],
            "footer": {"text": "官方與輔助行事曆｜僅供資訊參考，不構成投資建議"},
            "timestamp": now.isoformat()}


def health_embed(title: str, description: str, color: int = 0xF1C40F) -> dict[str, Any]:
    return {"author": {"name": "US MACRO WATCH｜系統監控"},
            "title": title,
            "description": description[:3800],
            "color": color,
            "footer": {"text": "自動健康監控｜相同來源異常每日最多通知一次"},
            "timestamp": datetime.now(timezone.utc).isoformat()}


def source_health_embed(errors: list[str], recoveries: list[str]) -> dict[str, Any]:
    """Explain both failed primary sources and successful fallbacks."""
    lines = [*(f"⚠️ 主來源失敗：{error}" for error in errors)]
    lines.extend(f"✅ 備援成功：{recovery}" for recovery in recoveries)
    if any("BLS 官方 API" in recovery for recovery in recoveries):
        lines.append("ℹ️ BLS API 可補 CPI／PPI／就業數據，但不能完全取代發布行事曆。")
    if recoveries:
        card = health_embed("🟡 部分來源異常｜備援正常", "\n".join(lines), 0xF1C40F)
        card['fields'] = [{'name': '🩺 資料狀態', 'value': '🟡 部分項目使用備援\n僅補足上列成功項目；其餘失敗項目仍未確認。', 'inline': False}]
        return card
    lines.append("❌ 目前沒有確認成功的對應備援；系統將於下次排程重試。")
    return health_embed("🔴 官方來源讀取失敗｜備援未確認", "\n".join(lines), 0xE74C3C)


def full_source_health_embed(statuses: list[tuple[str, str, bool]]) -> dict[str, Any]:
    """Render the once-daily report, including sources that are healthy."""
    failures = sum(not healthy for _, _, healthy in statuses)
    lines = [f"{'✅' if healthy else '❌'} **{name}**：{detail}" for name, detail, healthy in statuses]
    title = f"🟡 每日來源健康狀態｜{failures} 個來源異常" if failures else "🟢 每日來源健康狀態｜全部正常"
    lines.append("\n註：輔助行事曆只補足提醒時間；正式數據與原文連結仍以政府官方來源為準。")
    card = health_embed(title, "\n".join(lines), 0xF1C40F if failures else 0x2ECC71)
    if not statuses:
        card['title'] = '⚠️ 每日來源健康狀態｜尚無檢查結果'
        card['color'] = 0xF1C40F
        status_copy = '⚠️ 尚無來源檢查結果\n不能認定來源正常。'
    elif failures == len(statuses):
        status_copy = '❌ 本輪列出的來源皆失敗\n系統將於下次排程重試。'
    elif failures:
        status_copy = '⚠️ 部分來源異常\n正常與失敗項目如上列示，不等於所有來源失敗。'
    else:
        status_copy = '✅ 本輪列出的來源回應正常\n不代表涵蓋所有市場資料或事件。'
    card['fields'] = [{'name': '🩺 資料狀態', 'value': status_copy, 'inline': False}]
    return card


def load_state() -> dict[str, Any]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"sent": {}, "digests": []}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def legacy_run(now: datetime, dry_run: bool = False, force_digest: bool = False) -> tuple[int, int]:
    webhook = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook and not dry_run:
        raise RuntimeError("缺少 DISCORD_WEBHOOK_URL")
    webhook = webhook or "https://discord.invalid/webhook"
    state = load_state()
    source_baselines = {key: dict(state.get(key) or {})
                        for key in ('bls_api', 'official_pages')}
    source_errors: list[str] = []
    source_recoveries: list[str] = []
    calendar_error: str | None = None
    try:
        calendar = parse_bls_calendar(http_text(BLS_CALENDAR_URL))
    except Exception as exc:
        # BLS occasionally rejects GitHub-hosted runners with HTTP 403.  A
        # temporary calendar outage must not stop release-feed notifications.
        print(f"警告：BLS 官方行事曆暫時無法讀取：{exc}", file=sys.stderr)
        source_errors.append(f"BLS 行事曆：{type(exc).__name__} / {exc}")
        calendar_error = str(exc)
        calendar = []
    releases: list[dict[str, Any]] = []
    for provider, url in OFFICIAL_FEEDS:
        try:
            releases.extend(parse_feed(http_text(url), url, provider))
        except Exception as exc:
            if provider == "BLS":
                try:
                    api_releases = fetch_bls_api_releases(now, state)
                    releases.extend(api_releases)
                    source_recoveries.append("BLS 官方 API 正常（CPI／PPI／就業數據）")
                    print(f"BLS RSS 無法讀取，官方 API 備援成功（{len(api_releases)} 筆更新）")
                    continue
                except Exception as api_exc:
                    source_errors.append(f"BLS API 備援：{type(api_exc).__name__} / {api_exc}")
            print(f"警告：{provider} 官方來源暫時無法讀取：{exc}", file=sys.stderr)
            source_errors.append(f"{provider}：{type(exc).__name__} / {exc}")
    sent = state.setdefault("sent", {})
    digests = state.setdefault("digests", [])
    health_alerts = state.setdefault("health_alerts", {})
    local = now.astimezone(TAIPEI)
    # Version the key when the health-message semantics change so the improved
    # status is emitted once even if an older-format alert was already sent.
    health_key = f"sources:v2:{local:%Y-%m-%d}"
    log_webhook = os.environ.get("DISCORD_LOG_WEBHOOK_URL")
    if source_errors and log_webhook and health_key not in health_alerts:
        try:
            send_discord(log_webhook, source_health_embed(source_errors, source_recoveries),
                         dry_run, "bot_log")
            health_alerts[health_key] = local.date().isoformat()
        except Exception as exc:
            print(f"警告：健康監控通知無法送出：{exc}", file=sys.stderr)
    digest_key = local.strftime("%Y-%m-%d")
    if (force_digest or local.hour >= 7) and digest_key not in digests:
        if not slim_policy.enabled() or slim_policy.today_events(calendar, now):
            send_discord(webhook, daily_embed(calendar, now, calendar_error), dry_run)
        digests.append(digest_key)

    for event in calendar:
        minutes = (event["time"] - now).total_seconds() / 60
        key = f"pre:{event['id']}"
        if 0 <= minutes - PRE_ALERT_MINUTES <= PRE_ALERT_WINDOW_MINUTES and key not in sent:
            send_discord(webhook, pre_embed(event), dry_run)
            sent[key] = now.date().isoformat()
    for item in releases:
        age = (now - item["published"]).total_seconds() / 60
        key = f"release:{item['id']}"
        if 0 <= age <= RELEASE_BACKFILL_MINUTES and key not in sent:
            if not deliver_release(webhook, item, None, None, now, dry_run, health_alerts):
                retry_release_sources(state, source_baselines, item['rule']['key'])
                continue
            sent[key] = now.date().isoformat()
    cutoff = (now - timedelta(days=45)).date().isoformat()
    state["sent"] = {key: date for key, date in sent.items() if date >= cutoff}
    state["digests"] = [date for date in digests if date >= cutoff]
    state["health_alerts"] = {key: date for key, date in health_alerts.items() if date >= cutoff}
    if not dry_run:
        save_state(state)
    return len(calendar), len(releases)


def run(now: datetime, dry_run: bool = False, force_digest: bool = False,
        force_overview: bool = False) -> tuple[int, int]:
    """Complete macro radar pipeline with redundant calendars and full health reporting."""
    webhook = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook and not dry_run:
        raise RuntimeError("缺少 DISCORD_WEBHOOK_URL")
    webhook = webhook or "https://discord.invalid/webhook"
    state = load_state()
    source_baselines = {key: dict(state.get(key) or {})
                        for key in ('bls_api', 'official_pages')}
    errors: list[str] = []
    recoveries: list[str] = []
    statuses: list[tuple[str, str, bool]] = []

    snapshot_calendar: list[dict[str, Any]] = []
    try:
        official_calendar = parse_bls_calendar(http_text(BLS_CALENDAR_URL))
        statuses.append(("BLS 官方行事曆", f"正常，{len(official_calendar)} 個追蹤事件", True))
    except Exception as exc:
        errors.append(f"BLS 行事曆：{type(exc).__name__} / {exc}")
        statuses.append(("BLS 官方行事曆", f"{type(exc).__name__} / {exc}", False))
        try:
            official_calendar = fetch_bls_html_calendar(now)
            recoveries.append("BLS 官方 HTML 排程備援成功")
            statuses.append(("BLS 官方 HTML 排程", f"正常，{len(official_calendar)} 個追蹤事件", True))
        except Exception as html_exc:
            official_calendar = []
            errors.append(f"BLS HTML 排程：{type(html_exc).__name__} / {html_exc}")
            statuses.append(("BLS 官方 HTML 排程", f"{type(html_exc).__name__} / {html_exc}", False))
            try:
                snapshot_calendar, verified_at = validated_bls_snapshot(now)
                recoveries.append(f"BLS 官方年度排程快照備援成功（核對日 {verified_at}）")
                statuses.append(("BLS 官方年度排程快照", f"限已核對的{len(snapshot_calendar)}項；核對日 {verified_at}；有效31天，非即時主來源或完整日程", True))
            except Exception as snapshot_exc:
                errors.append(f"BLS 排程快照：{type(snapshot_exc).__name__} / {snapshot_exc}")
                statuses.append(("BLS 官方年度排程快照", f"{type(snapshot_exc).__name__} / {snapshot_exc}", False))
    auxiliary_calendar, auxiliary_ok = fetch_public_calendar()
    statuses.append(("輔助經濟行事曆", f"正常，{len(auxiliary_calendar)} 個追蹤事件" if auxiliary_ok else "所有端點皆無法讀取", auxiliary_ok))
    extended_calendar, extended_statuses = fetch_extended_calendar(now)
    statuses.extend((name, detail, healthy) for name, healthy, detail in extended_statuses)
    dynamic_calendar = merge_calendar_events(official_calendar, auxiliary_calendar)
    bls_calendar = supplement_dynamic_bls_calendar(dynamic_calendar, snapshot_calendar, now)
    calendar = merge_calendar_events(bls_calendar, extended_calendar)
    if slim_policy.enabled():
        calendar, speech_statuses = fed_speech_policy.enrich(calendar, state, now, http_text)
        statuses.extend(speech_statuses)
        errors.extend(f'{name}：{detail}' for name, detail, healthy in speech_statuses if not healthy)
    calendar_error = None if calendar else "官方與輔助行事曆皆無法讀取"
    # 2026-12-17 本人選：今日行事曆卡加台灣項目。只併進行事曆卡，不進結果卡、日報與總覽。
    member_calendar = calendar
    if slim_policy.enabled() and os.getenv("TW_CALENDAR", "0") == "1":  # 工作流程才開；測試不連網
        try:
            import tw_market
            taiwan, tw_statuses = tw_market.tw_events(now)
            member_calendar = merge_calendar_events(calendar, taiwan)
            statuses.extend((name, detail, healthy) for name, healthy, detail in tw_statuses)
            errors.extend(f'{name}：{detail}' for name, healthy, detail in tw_statuses if not healthy)
        except Exception as exc:
            statuses.append(("台灣行事曆", f"{type(exc).__name__} / {exc}", False))
            errors.append(f"台灣行事曆：{type(exc).__name__} / {exc}")

    releases: list[dict[str, Any]] = []
    for provider, url in OFFICIAL_FEEDS:
        try:
            parsed = parse_feed(http_text(url), url, provider)
            releases.extend(parsed)
            statuses.append((f"{provider} 官方動態", f"正常，讀取 {len(parsed)} 筆", True))
            if provider == "BLS":
                statuses.append(("BLS API 備援", "待命，本次無須啟用", True))
        except Exception as exc:
            errors.append(f"{provider}：{type(exc).__name__} / {exc}")
            statuses.append((f"{provider} 官方動態", f"{type(exc).__name__} / {exc}", False))
            if provider == "BLS":
                try:
                    fallback = fetch_bls_api_releases(now, state)
                    releases.extend(fallback)
                    recoveries.append("BLS 官方 API 備援成功，可取得 CPI、PPI、就業與 JOLTS 數據")
                    statuses.append(("BLS API 備援", f"正常，{len(fallback)} 筆候選更新", True))
                except Exception as api_exc:
                    errors.append(f"BLS API 備援：{type(api_exc).__name__} / {api_exc}")
                    statuses.append(("BLS API 備援", f"{type(api_exc).__name__} / {api_exc}", False))

    page_releases, healthy_pages, page_errors = fetch_official_page_releases(now, state)
    releases.extend(page_releases)
    statuses.extend((label, "官方頁面正常", True) for label in healthy_pages)
    for error in page_errors:
        errors.append(error)
        statuses.append((error.split("：", 1)[0], error.split("：", 1)[-1], False))

    # 2026-12-24 本人：其他總經卡也加備援。公布後原來源沒發出來才查 FRED，見 macro_fred。
    import macro_fred
    fred_releases, fred_errors = macro_fred.fetch(now, state, calendar, EVENT_RULES)
    releases.extend(fred_releases)
    errors.extend(fred_errors)
    statuses.extend((error.split("：", 1)[0], error.split("：", 1)[-1], False) for error in fred_errors)

    sent = state.setdefault("sent", {})
    digests = state.setdefault("digests", [])
    health_alerts = state.setdefault("health_alerts", {})
    daily_health = state.setdefault("daily_health", [])
    weekly_overviews = state.setdefault("weekly_overviews", [])
    previous_overview = state.get("overview_snapshot")
    local = now.astimezone(TAIPEI)
    log_webhook = os.environ.get("DISCORD_LOG_WEBHOOK_URL")
    health_key = f"sources:v3:{local:%Y-%m-%d}"
    if errors and log_webhook and health_key not in health_alerts:
        send_discord(log_webhook, source_health_embed(errors, recoveries), dry_run, "bot_log")
        health_alerts[health_key] = local.date().isoformat()
    digest_key = local.strftime("%Y-%m-%d")
    if (force_digest or local.hour >= 7) and log_webhook and digest_key not in daily_health:
        send_discord(log_webhook, full_source_health_embed(statuses), dry_run, "bot_log")
        daily_health.append(digest_key)
    week_key = f"{local:%G-W%V}"
    weekly_sent = False
    if not slim_policy.enabled() and (force_overview or (
        (force_digest or (local.weekday() == 0 and local.hour >= 7))
        and week_key not in weekly_overviews
    )):
        send_discord(webhook, macro_overview_embed(calendar, now, calendar_error), dry_run)
        weekly_overviews.append(week_key)
        weekly_sent = True
    if (force_digest or local.hour >= 7) and digest_key not in digests:
        # In slim mode, no tracked events for this local date means no member timetable.
        # Source failures are still reported to the admin log above. Do not
        # consume the daily key on a skip: a later source recovery or schedule
        # update must still be able to publish today's newly available events.
        if not slim_policy.enabled() or slim_policy.today_events(member_calendar, now, include_elapsed=True):
            cards = slim_policy.calendar_cards(member_calendar, now, calendar_error) if slim_policy.enabled() else [daily_embed(calendar, now, calendar_error)]
            for card in cards:
                page_key = f'calendar-page:{digest_key}:' + hashlib.sha256(json.dumps(card, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
                if page_key not in sent:
                    send_discord(webhook, card, dry_run)
                    sent[page_key] = local.date().isoformat()
                    if not dry_run:
                        save_state(state)
            digests.append(digest_key)

    if slim_policy.enabled():
        from macro_result_integrity import enrich
        from macro_calendar import with_schedule_reference
        releases = [enrich(row, lambda url: http_text(url, attempts=1), lambda url: http_bytes(url, attempts=1))
                    if 0 <= (now-row['published']).total_seconds()/60 <= RELEASE_BACKFILL_MINUTES
                    and f"release:{row['id']}" not in sent else row for row in releases]
        # Retail data month is cross-checked against the official schedule row.
        releases = [with_schedule_reference(row, calendar) for row in releases]
    pending_release_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in releases:
        age = (now - item["published"]).total_seconds() / 60
        event_key = item["rule"]["key"]
        official_time, _ = release_schedule_times(item, calendar, now)
        release_day = (official_time or item["published"]).astimezone(TAIPEI).date().isoformat()
        group_key = (event_key, release_day)
        if macro_fred.already_covered(item, sent):
            continue
        if 0 <= age <= RELEASE_BACKFILL_MINUTES and (not slim_policy.enabled() or event_key in slim_policy.RESULT_EVENTS):
            pending_release_groups.setdefault(group_key, []).append(item)
    pending_release_groups = {
        group_key: group
        for group_key, group in pending_release_groups.items()
        if f"release-event:{group_key[0]}:{group_key[1]}" not in sent
        and not any(f"release:{item['id']}" in sent for item in group)
    }
    # 原來源同一輪就有完整結果時，不管日期歸在哪一天，都不另外發備援。
    primary_ready = {event_key for (event_key, _), group in pending_release_groups.items()
                     if any(not macro_fred.is_fred(c) and not release_critical_missing(c) for c in group)}
    pending_release_groups = {group_key: kept for group_key, group in pending_release_groups.items()
                              if (kept := [c for c in group if not (macro_fred.is_fred(c) and group_key[0] in primary_ready)])}
    released_event_keys = {event_key for event_key, _ in pending_release_groups}

    current_overview = overview_snapshot(calendar, now)
    if previous_overview:
        # A temporary source outage must not erase a previously confirmed time
        # and then create a false "new schedule" notification on recovery.
        current_overview = {
            key: value if value is not None else previous_overview.get(key)
            for key, value in current_overview.items()
        }
    if previous_overview and not weekly_sent and not slim_policy.enabled():
        rows_by_key = {"+".join(keys): (keys, icon, label) for keys, icon, label in OVERVIEW_ROWS}
        changes = [(*rows_by_key[key], value) for key, value in current_overview.items()
                   if value is not None and value != previous_overview.get(key)
                   and not set(rows_by_key[key][0]).intersection(released_event_keys)]
        if changes:
            send_discord(webhook, overview_update_embed(changes, now), dry_run)
    state["overview_snapshot"] = current_overview

    for event in calendar:
        if slim_policy.enabled() and event["rule"]["key"] not in slim_policy.REMINDER_EVENTS:
            continue
        minutes = (event["time"] - now).total_seconds() / 60
        day_key = f"day-before:{event['id']}"
        if (not slim_policy.enabled() and event["rule"].get("priority") == "highest"
                and 0 <= minutes <= DAY_BEFORE_MINUTES
                and day_key not in sent):
            send_discord(webhook, pre_embed(event, day_before=True, minutes_until=minutes), dry_run)
            sent[day_key] = now.date().isoformat()
        pre_key = f"pre:{event['id']}"
        # GitHub scheduled workflows can be delayed.  Send on the closest run
        # within three hours rather than silently missing the event.
        due = slim_policy.reminder_due(event, now) if slim_policy.enabled() else 0 <= minutes <= 180
        if due and pre_key not in sent:
            send_discord(webhook, pre_embed(event, minutes_until=minutes), dry_run)
            sent[pre_key] = now.date().isoformat()
    for (event_key, release_day), group in pending_release_groups.items():
        item = max(group, key=lambda candidate: (
            not bool(release_critical_missing(candidate)),
            not candidate["id"].startswith("bls-api-"),
            len(candidate.get("summary") or ""),
        ))
        official_time, next_time = release_schedule_times(item, calendar, now)
        if not deliver_release(webhook, item, official_time, next_time, now, dry_run, health_alerts):
            retry_release_sources(state, source_baselines, event_key)
            continue
        sent[f"release-event:{event_key}:{release_day}"] = now.date().isoformat()
        for candidate in group:
            sent[f"release:{candidate['id']}"] = now.date().isoformat()
        macro_fred.mark_sent(item, sent, now)

    cutoff = (now - timedelta(days=45)).date().isoformat()
    state["sent"] = {key: date for key, date in sent.items() if date >= cutoff}
    state["digests"] = [date for date in digests if date >= cutoff]
    state["health_alerts"] = {key: date for key, date in health_alerts.items() if date >= cutoff}
    state["daily_health"] = [date for date in daily_health if date >= cutoff]
    state["weekly_overviews"] = weekly_overviews[-12:]
    if not dry_run:
        save_state(state)
    return len(calendar), len(releases)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--digest", action="store_true")
    parser.add_argument("--overview", action="store_true")
    parser.add_argument("--test-notification", action="store_true")
    parser.add_argument("--source-check", action="store_true")
    args = parser.parse_args()
    try:
        if args.source_check:
            counts: dict[str, int] = {}
            try:
                counts["BLS_CALENDAR"] = len(parse_bls_calendar(http_text(BLS_CALENDAR_URL)))
            except Exception:
                counts["BLS_CALENDAR"] = -1
                try:
                    counts["BLS_HTML_CALENDAR"] = len(fetch_bls_html_calendar(datetime.now(timezone.utc)))
                except Exception:
                    counts["BLS_HTML_CALENDAR"] = -1
                    snapshot, _ = validated_bls_snapshot(datetime.now(timezone.utc))
                    counts["BLS_SCHEDULE_SNAPSHOT"] = len(snapshot)
            for provider, url in OFFICIAL_FEEDS:
                try:
                    counts[provider] = len(parse_feed(http_text(url), url, provider))
                except Exception:
                    counts[provider] = -1
                    if provider == "BLS":
                        fetch_bls_api_releases(datetime.now(timezone.utc), load_state())
                        counts["BLS_API_FALLBACK"] = len(BLS_API_GROUPS)
            auxiliary, auxiliary_ok = fetch_public_calendar()
            counts["AUXILIARY_CALENDAR"] = len(auxiliary) if auxiliary_ok else -1
            _, healthy_pages, page_errors = fetch_official_page_releases(datetime.now(timezone.utc), load_state())
            counts["OFFICIAL_PAGES"] = len(healthy_pages) if not page_errors else -len(page_errors)
            extended, extended_statuses = fetch_extended_calendar(datetime.now(timezone.utc))
            counts["EXTENDED_OFFICIAL_CALENDARS"] = len(extended) if all(item[1] for item in extended_statuses) else -1
            print("官方來源檢查成功：" + ", ".join(f"{name}={count}" for name, count in counts.items()))
            return 0
        if args.test_notification:
            webhook = os.environ.get("DISCORD_TEST_WEBHOOK_URL")
            if not webhook:
                raise RuntimeError("缺少 DISCORD_TEST_WEBHOOK_URL；測試通知禁止改送正式頻道")
            now = datetime.now(timezone.utc)
            # BLS rows use the verified official schedule even in test messages.
            # Only non-BLS rows remain simulated for layout coverage.
            sample_events, verified_at = load_bls_schedule_snapshot()
            for offset, key in ((9, "pce"), (16, "claims")):
                sample_events.append({
                    "id": f"test-{key}",
                    "time": now + timedelta(days=offset),
                    "rule": next(rule for rule in EVENT_RULES if rule["key"] == key),
                })
            overview = macro_overview_embed(sample_events, now)
            overview["title"] = "🧪 測試｜📋 美國總經監控總覽"
            overview["footer"]["text"] = f"BLS 日期為官方排程（核對日 {verified_at}）｜其他日期為版面測試"
            send_discord(webhook, overview, False)
            changed_rows = []
            for key, icon, label in (("cpi", "🔴", "CPI"), ("ppi", "🟠", "PPI")):
                event = next(item for item in sample_events if item["rule"]["key"] == key)
                changed_rows.append(((key,), icon, label, event["time"].isoformat()))
            update_preview = overview_update_embed(changed_rows, now)
            update_preview["title"] = "🧪 測試｜🔄 美國總經監控總覽更新"
            update_preview["footer"]["text"] = f"BLS 官方排程更新預覽｜核對日 {verified_at}"
            send_discord(webhook, update_preview, False)
            jobs_rule = next(rule for rule in EVENT_RULES if rule["key"] == "jobs")
            next_jobs = next(
                (event["time"] for event in sample_events
                 if event["rule"]["key"] == "jobs" and event["time"] > now),
                now + timedelta(days=28),
            )
            release_preview = release_embed({
                "id": "test-jobs-release",
                "title": jobs_rule["name"],
                "summary": (
                    "Payroll employment changed -23 thousand; previous payroll change was +147 thousand; "
                    "unemployment rate was 4.1 percent; previous unemployment rate was 4.0 percent."
                ),
                "url": jobs_rule["source"],
                "published": now,
                "rule": jobs_rule,
            }, now - timedelta(minutes=3), next_jobs)
            release_preview["title"] = "🧪 測試｜" + release_preview["title"]
            send_discord(webhook, release_preview, False)
            if webhook:
                send_discord(webhook, health_embed(
                    "✅ 健康監控測試成功",
                    "測試通知已成功執行，GitHub Actions、Discord Webhook 與通知程式皆可正常運作。",
                    0x2ECC71,
                ), False, "bot_log")
            print("完成：已送出 Discord 測試通知")
            return 0
        calendar_count, release_count = run(
            datetime.now(timezone.utc), args.dry_run, args.digest, args.overview
        )
        print(f"完成：行事曆 {calendar_count} 筆，官方更新 {release_count} 筆")
        return 0
    except Exception as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
