"""One UTC slot schedule for scanner admission and publication auditing."""
from datetime import date

SLOT_HOURS = (2, 8, 14, 20)
SATURDAY_LATE_START = date(2026, 12, 19)


def scheduled_scan_slots(day: date) -> tuple[int, ...]:
    weekday = day.weekday()
    if weekday <= 4:
        return (0, 1, 2, 3)
    if weekday == 5:
        # Multiple early-Saturday archives show terminal closes unavailable
        # on the quote feed while the later slot can verify the same session.
        # Move one slot, not the thresholds or the two-slot Saturday budget.
        return (1, 2) if day >= SATURDAY_LATE_START else (0, 1)
    return ()
