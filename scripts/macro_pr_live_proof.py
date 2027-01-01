"""Restrict a live FRED proof to PRs that could change the FRED result path.

The deterministic macro suites remain mandatory for all PRs. Unknown or
unreadable diff scopes require the live proof, never a successful skip.
"""
from pathlib import Path
import sys

# Only the calendar fixture and its CI scope mechanism are exempt. All
# production source changes, dependencies, and unknown paths stay strict.
CALENDAR_ONLY = frozenset({
    "scripts/macro_pr_live_proof.py",
    "tests/test_update_macro_events.py",
    ".github/workflows/update-macro-events.yml",
})


def requires_fred_live_proof(paths):
    paths = set(paths)
    return not paths or not paths <= CALENDAR_ONLY


def main():
    raw = Path(sys.argv[1]).read_bytes()
    if raw and not raw.endswith(b"\0"):
        raise ValueError("incomplete git name-only stream")
    paths = raw.decode("utf-8").split("\0")[:-1]
    print("true" if requires_fred_live_proof(paths) else "false")


if __name__ == "__main__":
    main()
