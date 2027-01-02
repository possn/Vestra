"""Select the live proof for the changed macro source, failing closed.

All deterministic macro suites remain mandatory. A single central-bank calendar-only change
must prove the actual official schedule, while FRED-sensitive and unrecognized
changes keep the existing strict FRED result proof.
"""
import ast
from pathlib import Path
import subprocess
import sys

CALENDAR_ONLY = frozenset({
    "scripts/macro_pr_live_proof.py",
    "tests/test_update_macro_events.py",
    ".github/workflows/update-macro-events.yml",
})
PARSER = "scripts/update_macro_events.py"
FED_PROOF = "scripts/check_fed_calendar_live.py"
ECB_PROOF = "scripts/check_ecb_calendar_live.py"


def _calendar_body_and_remainder(source, name):
    tree = ast.parse(source)
    matches = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    if len(matches) != 1:
        raise ValueError(f"missing or ambiguous {name}")
    function = matches[0]
    if not function.body:
        raise ValueError(f"empty {name}")
    # Preserve the signature, decorators and every byte outside the function
    # body. Imports, shared helpers, adapters and BLS paths cannot be changed.
    lines = source.splitlines(keepends=True)
    start = function.body[0].lineno - 1
    end = function.end_lineno
    signature = ast.dump(function.args), ast.dump(function.returns) if function.returns else None
    return ''.join(lines[:start] + lines[end:]), signature, ast.dump(ast.Module(body=function.body, type_ignores=[]))


def calendar_only_change(before, after, name):
    if not isinstance(before, str) or not isinstance(after, str):
        return False
    try:
        old, old_sig, old_body = _calendar_body_and_remainder(before, name)
        new, new_sig, new_body = _calendar_body_and_remainder(after, name)
        return old == new and old_sig == new_sig and old_body != new_body
    except (SyntaxError, ValueError, TypeError):
        return False


def proof_scope(paths, before=None, after=None):
    paths = set(paths)
    if not paths:
        return "fred"
    if paths <= CALENDAR_ONLY:
        return "fixture"
    for source, proof in (("fed", FED_PROOF), ("ecb", ECB_PROOF)):
        if (PARSER in paths and paths <= CALENDAR_ONLY | {PARSER, proof}
                and calendar_only_change(before, after, source + "_events")):
            return source
    return "fred"


def requires_fred_live_proof(paths, before=None, after=None):
    return proof_scope(paths, before, after) == "fred"


def main():
    raw = Path(sys.argv[1]).read_bytes()
    if raw and not raw.endswith(b"\0"):
        raise ValueError("incomplete git name-only stream")
    paths = raw.decode("utf-8").split("\0")[:-1]
    before = after = None
    if PARSER in paths and len(sys.argv) == 3:
        try:
            before = subprocess.check_output(["git", "show", f"{sys.argv[2]}:{PARSER}"], text=True)
            after = subprocess.check_output(["git", "show", f"HEAD:{PARSER}"], text=True)
        except (subprocess.CalledProcessError, UnicodeError):
            pass  # Unknown production scope keeps strict FRED proof.
    print(proof_scope(paths, before, after))


if __name__ == "__main__":
    main()
