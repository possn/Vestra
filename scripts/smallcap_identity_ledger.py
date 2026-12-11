"""Identity-only Small Caps continuity; never a source of current eligibility."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

KEY = "smallcap_recent_identity_recovery"
SCHEMA_VERSION = 1
EXPIRY = dt.timedelta(days=14)
RETRY_AFTER = dt.timedelta(days=7)
MAX_RECENT = 6
MAX_CONTINUITY = 24
MAX_TRACKED_IDENTITIES = 1600
SYMBOL = re.compile(r"[A-Z][A-Z0-9-]{0,15}")


def _stamp(value):
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return when.astimezone(dt.timezone.utc) if when.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _name(symbol, name):
    if (not isinstance(symbol, str) or not SYMBOL.fullmatch(symbol)
            or not isinstance(name, str) or not any(c.isalpha() for c in name)
            or name.strip().casefold() == symbol.casefold()):
        return None
    return name.strip()


def load_bootstrap(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schema_version") == SCHEMA_VERSION and isinstance(data.get("names"), dict):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def maintain_ledger(saved, bootstrap, prior_rows, prior_members, prior_stamp,
                    current_source, historical_seed, now):
    """Persist only archive names/timestamps, and never extend expiry on queue rewrites."""
    cutoff = now - EXPIRY
    records = {}
    expired = set()

    def offer(symbol, name, seen, attempted=None):
        name = _name(symbol, name)
        if name is None or symbol in historical_seed or seen is None or seen > now:
            return
        if seen < cutoff:
            expired.add(symbol)
            return
        old = records.get(symbol)
        old_seen = _stamp(old["last_canonical_identity_at"]) if old else None
        if old_seen is not None and seen <= old_seen:
            return
        if attempted is None and old and old["name"] == name:
            attempted = _stamp(old.get("last_attempted_at"))
        records[symbol] = {"name": name, "last_canonical_identity_at": seen.isoformat(),
                           "last_attempted_at": attempted.isoformat() if attempted else None}

    if isinstance(saved, dict) and saved.get("schema_version") == SCHEMA_VERSION:
        for symbol, row in (saved.get("entries") or {}).items() if isinstance(saved.get("entries"), dict) else ():
            if isinstance(row, dict):
                seen = _stamp(row.get("last_canonical_identity_at"))
                attempted = _stamp(row.get("last_attempted_at"))
                if attempted is not None and (seen is None or not seen <= attempted <= now):
                    attempted = None
                offer(symbol, row.get("name"), seen, attempted)
    supplemental = bootstrap.get("additional_fresh_sources")
    for group in [bootstrap] + (supplemental if isinstance(supplemental,list) else []):
        if not isinstance(group,dict) or not isinstance(group.get("names"),dict):
            continue
        if group is not bootstrap and not re.fullmatch(r"[a-f0-9]{40}",str(group.get("source_commit") or "")):
            continue
        for symbol,name in group["names"].items():
            offer(symbol,name,_stamp(group.get("source_index_generated_at")))

    snapshot = _stamp(prior_stamp)
    # Record the observed timestamp before a source member becomes carried.
    # A still-active identity is dormant and never uses a continuity request.
    for symbol in sorted(prior_members):
        row = prior_rows[symbol]
        # An already queued record cannot renew its expiry using a carried or
        # replayed catalogue observation. Fresh restored source rows may do so.
        state = str(row.get("pipeline_status") or "").lower()
        if ("carried" in state or "metadata" in state or state.endswith("catalog_only")
                or row.get("data_confidence") == "metadata_only"):
            continue
        offer(symbol, row.get("name"), snapshot)

    # A newer canonical observation outside the qualifying cohort supersedes
    # the older identity entry. Source members are not rechecked by this lane.
    for symbol in (records.keys() & prior_rows.keys()) - prior_members:
        del records[symbol]
    if len(records)>MAX_TRACKED_IDENTITIES:
        # Keep queued identities before dormant source identities; within a
        # lane retain latest real proof and break ties deterministically.
        order=sorted(records,key=lambda symbol:(symbol in current_source,
            -_stamp(records[symbol]["last_canonical_identity_at"]).timestamp(),symbol))
        records={symbol:records[symbol] for symbol in order[:MAX_TRACKED_IDENTITIES]}
    return records, len(expired - records.keys())


def plan_refresh(legacy_candidates, records, current_source, nonpriority_budget, now):
    """Reserve 6/24 (and never more) for recent identities; reuse remaining slots."""
    available = min(MAX_CONTINUITY, nonpriority_budget // 6)
    recent = set(records) - current_source
    legacy = sorted(set(legacy_candidates) - current_source - recent)
    budget = min(available, len(recent) + len(legacy))
    ready = {symbol for symbol in recent if not records[symbol]["last_attempted_at"]
             or _stamp(records[symbol]["last_attempted_at"]) <= now - RETRY_AFTER}
    recent_count = min(MAX_RECENT, available // 4, len(ready))
    ordered = sorted(ready, key=lambda symbol: (
        records[symbol]["last_attempted_at"] or "",
        records[symbol]["last_canonical_identity_at"], symbol))
    selected_recent = ordered[:recent_count]
    first = now.date().toordinal() * budget % len(legacy) if legacy else 0
    selected_legacy = (legacy[first:] + legacy[:first])[:budget - len(selected_recent)]
    return selected_recent, selected_legacy, len(recent), len(legacy)


def record_attempts(records, attempted, when):
    """Only update attempt timestamps; an attempt never refreshes identity age."""
    for symbol in set(attempted) & records.keys():
        records[symbol]["last_attempted_at"] = when.isoformat()


def payload(records, *, expired, selected, attempted, restored, emitted, active=()):
    return {"schema_version": SCHEMA_VERSION, "purpose": "identity_recheck_not_live_eligibility",
            "identity_expiry_days": EXPIRY.days, "entries": records,
            "latest_run": {"queued": len(records.keys()-set(active)), "tracked": len(records), "expired": expired,
                           "selected": sorted(selected), "attempted": sorted(attempted),
                           "freshly_validated": sorted(restored), "emitted_before_publication": sorted(emitted)}}
