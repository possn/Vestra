#!/usr/bin/env python3
"""Refresh Vestra's compact macro calendar from official sources.

Runtime browser code never calls these sources directly. This script runs in CI,
validates each source independently, and updates data/macro-events.json. A failed
source keeps its previously validated future events instead of deleting them.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import pandas as pd
import requests
from lxml import html

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "macro-events.json"
UA = "Vestra/1.0 macro-calendar (+https://github.com/possn/Vestra)"
TIMEOUT = 25

SOURCES = {
    "fed": ("Federal Reserve FOMC calendar", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "bls": ("U.S. Bureau of Labor Statistics release calendar", "https://www.bls.gov/schedule/news_release/bls.ics"),
    "bea": ("U.S. Bureau of Economic Analysis release schedule", "https://www.bea.gov/news/schedule"),
    "ecb": ("ECB Governing Council calendar", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
    "census": ("U.S. Census Bureau economic indicator release calendar", "https://www.census.gov/economic-indicators/calendar-listview.html"),
}

MONTHS = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5, "June": 6,
    "July": 7, "August": 8, "September": 9, "October": 10, "November": 11, "December": 12,
}


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8"})
    return s


def fetch_text(s: requests.Session, url: str) -> str:
    r = s.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    return r.text


def iso(d: date) -> str:
    return d.isoformat()


def reference_month(raw: str) -> str:
    match = re.search(r"\bfor\s+([A-Z][a-z]+\s+\d{4})\b", raw)
    return match.group(1) if match else ""


def bls_events(s: requests.Session) -> list[dict]:
    text = fetch_text(s, SOURCES["bls"][1]).replace("\r\n", "\n")
    # RFC5545 line unfolding.
    text = re.sub(r"\n[ \t]", "", text)
    blocks = re.findall(r"BEGIN:VEVENT\n(.*?)\nEND:VEVENT", text, flags=re.S)
    out: list[dict] = []
    mapping = [
        ("Consumer Price Index", "CPI EUA", "inflation", "high"),
        ("Producer Price Index", "PPI EUA", "inflation", "high"),
        ("Employment Situation", "NFP EUA", "labour", "critical"),
        ("Job Openings and Labor Turnover Survey", "JOLTS", "labour", "high"),
    ]
    for block in blocks:
        summary_m = re.search(r"^SUMMARY(?:;[^:]*)?:(.+)$", block, flags=re.M)
        start_m = re.search(r"^DTSTART(?:;[^:]*)?:(\d{8})(?:T(\d{4,6}))?", block, flags=re.M)
        if not summary_m or not start_m:
            continue
        summary = summary_m.group(1).replace("\\,", ",").strip()
        chosen = next((item for item in mapping if item[0].lower() in summary.lower()), None)
        if not chosen:
            continue
        d = datetime.strptime(start_m.group(1), "%Y%m%d").date()
        hm = start_m.group(2) or ""
        time_local = f"{hm[:2]}:{hm[2:4]} ET" if len(hm) >= 4 else None
        needle, short_title, category, importance = chosen
        ref = reference_month(summary)
        if short_title == "NFP EUA":
            title = f"Payrolls / NFP EUA · {ref}" if ref else "Payrolls / NFP EUA"
        else:
            title = f"{short_title} · {ref}" if ref else short_title
        event = {
            "date": iso(d), "title": title, "short_title": short_title,
            "category": category, "region": "EUA", "importance": importance, "source": "bls",
        }
        if time_local:
            event["time_local"] = time_local
        out.append(event)
    return out


def bls_monthly_events(s: requests.Session, today: date, fetch_page=None) -> list[dict]:
    """Bounded alternate official transport when the BLS subscription trails."""
    fetch_page = fetch_page or fetch_text
    month_start = today.replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    names = {
        "Consumer Price Index": ("CPI EUA", "inflation", "high"),
        "Producer Price Index": ("PPI EUA", "inflation", "high"),
        "Employment Situation": ("NFP EUA", "labour", "critical"),
        "Job Openings and Labor Turnover Survey": ("JOLTS", "labour", "high"),
    }
    out = []
    for month in (month_start, next_month):
        url = f"https://www.bls.gov/schedule/{month.year}/{month.month:02d}_sched_list.htm"
        try:
            page = html.fromstring(fetch_page(s, url))
        except (requests.RequestException, ValueError, html.etree.ParserError):
            continue
        for row in page.xpath("//tr[td[@class='date-cell'] and td[@class='desc-cell']]"):
            cells = {td.get("class"): " ".join(td.text_content().split()) for td in row.xpath("./td")}
            strong = row.xpath("./td[@class='desc-cell']//strong")
            name = " ".join(strong[0].text_content().split()) if len(strong) == 1 else ""
            if name not in names:
                continue
            dm = re.fullmatch(r"[A-Za-z]+, ([A-Za-z]+) (\d{1,2}), (\d{4})", cells.get("date-cell", ""))
            tm = re.fullmatch(r"(0?[1-9]|1[0-2]):([0-5]\d) (AM|PM)", cells.get("time-cell", ""))
            if not dm or not tm:
                continue
            try:
                released = date(int(dm[3]), MONTHS[dm[1]], int(dm[2]))
            except (KeyError, ValueError):
                continue
            if released < today or released.replace(day=1) != month:
                continue
            short_title, category, importance = names[name]
            ref = re.fullmatch(re.escape(name) + r" for ([A-Za-z]+ \d{4})", cells.get("desc-cell", ""))
            title = "Payrolls / NFP EUA" if short_title == "NFP EUA" else short_title
            if ref:
                title += " · " + ref[1]
            hour_24 = int(tm[1]) % 12 + (12 if tm[3] == "PM" else 0)
            out.append({
                "date": iso(released), "title": title, "short_title": short_title,
                "category": category, "region": "EUA", "importance": importance, "source": "bls",
                "time_local": f"{hour_24:02d}:{tm[2]} ET", "schedule_transport": "official_monthly",
                "schedule_source_url": url,
            })
    return out


def fed_events(s: requests.Session) -> list[dict]:
    page = fetch_text(s, SOURCES["fed"][1])
    txt = " ".join(html.fromstring(page).text_content().split())
    today = date.today()
    out: list[dict] = []
    months = "|".join(MONTHS)
    for year in range(today.year, today.year + 3):
        # The Fed page orders the current year, historical years, then the future
        # year. Stop at the next FOMC heading of *any* year, otherwise historical
        # month/day pairs get reinterpreted as meetings in the current year.
        match = re.search(rf"{year}\s+FOMC Meetings(.*?)(?=\d{{4}}\s+FOMC Meetings|Note:|$)", txt, flags=re.I)
        if not match:
            continue
        section = match.group(1)
        for m in re.finditer(rf"\b({months})\s+(\d{{1,2}})-(\d{{1,2}})(\*)?", section):
            # The Fed labels strategy-only meetings immediately after their
            # dates. The investor calendar lists scheduled policy decisions,
            # not strategy discussions with no announced decision time.
            if re.match(r"\s+Monetary Policy Strategy Meeting\b", section[m.end():], flags=re.I):
                continue
            month = MONTHS[m.group(1)]
            start = date(year, month, int(m.group(2)))
            end = date(year, month, int(m.group(3)))
            projections = bool(m.group(4))
            out.append({
                "date": iso(start), "date_end": iso(end),
                "title": "FOMC · reunião + projeções económicas" if projections else "FOMC · reunião de política monetária",
                "short_title": "FOMC", "category": "central_bank", "region": "EUA",
                "importance": "critical", "source": "fed",
            })
    return out


def ecb_events(s: requests.Session) -> list[dict]:
    page = fetch_text(s, SOURCES["ecb"][1])
    tree = html.fromstring(page)
    out: list[dict] = []
    pending_day1: date | None = None
    # The official calendar is a definition list. Bind each date only to its
    # immediately following description, never to the next meeting's text.
    for node in tree.xpath("//dl/dt"):
        day = " ".join(node.text_content().split())
        if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", day):
            continue
        d = datetime.strptime(day, "%d/%m/%Y").date()
        following = node.getnext()
        if following is None or following.tag != "dd":
            pending_day1 = None
            continue
        desc = " ".join(following.text_content().lower().split())
        if ("governing council" not in desc or "monetary policy meeting" not in desc
                or "non-monetary policy meeting" in desc):
            pending_day1 = None
            continue
        if "day 2" in desc:
            event = {
                "title": "BCE · reunião de política monetária",
                "short_title": "BCE", "category": "central_bank", "region": "Eurozona",
                "importance": "high", "source": "ecb",
            }
            if pending_day1 and 0 < (d - pending_day1).days <= 2:
                event.update(date=iso(pending_day1), date_end=iso(d))
            else:
                # The decision day itself is official; do not invent a start.
                event.update(date=iso(d), title="BCE · decisão de política monetária", time_local="14:15 CET")
            out.append(event)
            pending_day1 = None
        else:
            # Some official first-day rows omit the Day 1 label. The actual
            # preceding monetary-policy date, not a guessed prior day, is used.
            pending_day1 = d
    return out


def _table_rows(url: str) -> list[list[str]]:
    tables = pd.read_html(url)
    rows: list[list[str]] = []
    for df in tables:
        for values in df.astype(str).values.tolist():
            rows.append([str(v).strip() for v in values])
    return rows


def bea_events(s: requests.Session) -> list[dict]:
    """Read official schedule tables using their explicit release year.

    The current-year page may have no remaining table in December. The
    next-year page is a separate official source; never roll old rows forward.
    """
    out: list[dict] = []
    today = date.today()
    months = "|".join(MONTHS)
    for year, url in (
        (today.year, SOURCES["bea"][1]),
        (today.year + 1, SOURCES["bea"][1] + "/next-year"),
    ):
        try:
            page = html.fromstring(fetch_text(s, url))
        except (requests.RequestException, ValueError, html.etree.ParserError):
            continue
        for table in page.xpath("//table[@id='release-schedule-table']"):
            headers = [" ".join(th.text_content().split()) for th in table.xpath("./thead/tr/th")]
            if f"Year {year}" not in headers:
                continue
            for row in table.xpath("./tbody/tr"):
                dates = row.xpath("./td[contains(concat(' ', normalize-space(@class), ' '), ' scheduled-date ')]/div[@class='release-date']")
                times = row.xpath("./td[contains(concat(' ', normalize-space(@class), ' '), ' scheduled-date ')]/small")
                titles = row.xpath("./td[contains(concat(' ', normalize-space(@class), ' '), ' release-title ')]")
                if len(dates) != 1 or len(times) != 1 or len(titles) != 1:
                    continue
                release = " ".join(titles[0].text_content().split())
                if re.match(r"^GDP \((?:Advance|Second|Third) Estimate\)", release):
                    short, category = "GDP EUA", "growth"
                    reference = release.removeprefix("GDP ")
                elif release.startswith("Personal Income and Outlays,"):
                    short, category = "PCE EUA", "inflation"
                    reference = release.removeprefix("Personal Income and Outlays, ")
                else:
                    continue
                dm = re.fullmatch(rf"({months}) (\d{{1,2}})", " ".join(dates[0].text_content().split()))
                tm = re.fullmatch(r"(0?[1-9]|1[0-2]):([0-5]\d) (AM|PM)", " ".join(times[0].text_content().split()))
                if not dm or not tm:
                    continue
                try:
                    d = date(year, MONTHS[dm[1]], int(dm[2]))
                except ValueError:
                    continue
                hour = int(tm[1]) % 12 + (12 if tm[3] == "PM" else 0)
                out.append({
                    "date": iso(d), "title": f"{short} · {reference}",
                    "short_title": short, "category": category, "importance": "high",
                    "region": "EUA", "source": "bea",
                    "time_local": f"{hour:02d}:{tm[2]} ET",
                    "schedule_source_url": url,
                })
    return out


def census_events(_: requests.Session) -> list[dict]:
    rows = _table_rows(SOURCES["census"][1])
    out: list[dict] = []
    for row in rows:
        joined = " | ".join(row)
        if "Advance Monthly Sales for Retail and Food Services" not in joined:
            continue
        dmatch = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s*(\d{4})\b", joined)
        if not dmatch:
            continue
        d = date(int(dmatch.group(3)), MONTHS[dmatch.group(1)], int(dmatch.group(2)))
        tmatch = re.search(r"\b(\d{1,2}:\d{2})\s*(AM|PM)\b", joined, flags=re.I)
        period = ""
        for cell in reversed(row):
            if re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}\b", cell):
                period = cell
                break
        event = {
            "date": iso(d), "title": f"Retail Sales EUA · {period}" if period else "Retail Sales EUA",
            "short_title": "Retail Sales", "category": "activity", "region": "EUA",
            "importance": "high", "source": "census",
        }
        if tmatch:
            event["time_local"] = f"{tmatch.group(1)} {tmatch.group(2).upper()} ET"
        out.append(event)
    return out


ADAPTERS: dict[str, Callable[[requests.Session], list[dict]]] = {
    "bls": bls_events,
    "fed": fed_events,
    "ecb": ecb_events,
    "bea": bea_events,
    "census": census_events,
}


def validate_events(source: str, events: list[dict], today: date) -> list[dict]:
    valid: list[dict] = []
    seen = set()
    for event in events:
        if event.get("source") != source:
            continue
        try:
            d = date.fromisoformat(str(event["date"]))
        except Exception:
            continue
        if d < today - timedelta(days=90) or d > today + timedelta(days=550):
            continue
        key = (event.get("date"), event.get("date_end"), event.get("short_title"), event.get("source"))
        if key in seen:
            continue
        seen.add(key)
        valid.append(event)
    future = [e for e in valid if date.fromisoformat(e["date"]) >= today]
    if not future:
        raise RuntimeError(f"{source}: no plausible future events")
    return sorted(valid, key=lambda e: (e["date"], e.get("short_title", "")))


def load_previous() -> dict:
    try:
        return json.loads(OUTPUT.read_text(encoding="utf-8"))
    except Exception:
        return {"events": []}


def main() -> int:
    today = date.today()
    previous = load_previous()
    previous_events = previous.get("events") if isinstance(previous.get("events"), list) else []
    s = session()
    merged: list[dict] = []
    statuses: dict[str, dict] = {}

    for source, adapter in ADAPTERS.items():
        try:
            fresh = validate_events(source, adapter(s), today)
            merged.extend(fresh)
            snapshot_stamps = {e.get("schedule_snapshot_read_at") for e in fresh if e.get("schedule_transport") == "official_monthly_snapshot"}
            if snapshot_stamps:
                statuses[source] = {"state": "fallback", "count": len(fresh), "transport": "official_monthly_snapshot", "source_read_at": min(snapshot_stamps)}
            else:
                statuses[source] = {"state": "fresh", "count": len(fresh)}
        except Exception as exc:
            fallback = [e for e in previous_events if e.get("source") == source]
            fallback = [e for e in fallback if str(e.get("date", "")) >= iso(today - timedelta(days=90))]
            if not fallback:
                raise RuntimeError(f"{source} refresh failed and no validated fallback exists: {exc}") from exc
            merged.extend(fallback)
            statuses[source] = {"state": "fallback", "count": len(fallback), "error": str(exc)[:240]}

    # Retain recent validated historical events even when an official schedule
    # endpoint only returns upcoming dates. This lets downstream enrichers
    # reconcile delayed official results without inventing missing values.
    recent_floor = iso(today - timedelta(days=90))
    fresh_keys = {
        (e.get("date"), e.get("date_end"), e.get("short_title"), e.get("source"))
        for e in merged
    }
    for event in previous_events:
        if not isinstance(event, dict) or event.get("source") not in ADAPTERS:
            continue
        key = (event.get("date"), event.get("date_end"), event.get("short_title"), event.get("source"))
        if key in fresh_keys:
            continue
        day = str(event.get("date") or "")
        if recent_floor <= day < iso(today):
            merged.append(event)
            fresh_keys.add(key)

    dedup = {}
    for event in merged:
        key = (event.get("date"), event.get("date_end"), event.get("short_title"), event.get("source"))
        dedup[key] = event
    events = sorted(dedup.values(), key=lambda e: (e.get("date", ""), e.get("short_title", "")))

    payload = {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "window": "official schedules; refreshed automatically with per-source fail-closed fallback",
        "sources": {key: label for key, (label, _) in SOURCES.items()},
        "source_status": statuses,
        "events": events,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "sources": statuses}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
