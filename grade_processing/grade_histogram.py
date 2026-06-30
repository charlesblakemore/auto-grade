"""
Standalone ASCII grade-distribution histogram helper.

Provides print_grade_histogram(unrounded_counts, rounded_counts=None, ordered_grades=None)
which attempts a simple ASCII bar chart showing unrounded counts (#), rounded-up increments (+),
and rounded-down losses (-).

This is intentionally lightweight and makes a best-effort rendering on terminals of varying widths.
"""

from typing import Dict, Iterable, Optional


def _to_dict(maybe):
    if maybe is None:
        return {}
    try:

        # pandas Series or dict-like
        return dict(maybe.to_dict())
    except Exception:
        try:
            return dict(maybe)
        except Exception:
            return {}


def print_grade_histogram(
        unrounded_counts: Optional[Dict[str, int]],
        rounded_counts: Optional[Dict[str, int]] = None,
        ordered_grades: Optional[Iterable[str]] = None, max_width: int = 40
    ) -> None:
    """Print a simple ASCII histogram for grade distributions.

    - unrounded_counts: dict-like grade -> count
    - rounded_counts: dict-like grade -> count (may be empty)
    - ordered_grades: sequence of grades in preferred display order
    - max_width: maximum bar width in characters
    """
    u = _to_dict(unrounded_counts)
    r = _to_dict(rounded_counts)

    # If rounded counts not provided, assume no change (avoid showing spurious losses)
    if not r:
        r = dict(u)

    # Build ordered list of grades
    if ordered_grades:
        grades = list(ordered_grades)

        # add any extras not in ordered list
        extras = [g for g in sorted(set(list(u.keys()) + list(r.keys()))) if g not in grades]
        grades.extend(extras)
    else:
        grades = sorted(set(list(u.keys()) + list(r.keys())))

    if not grades:
        print("(No grade data to display)")
        return

    max_count = 0
    for g in grades:
        max_count = max(max_count, u.get(g, 0), r.get(g, 0))
    if max_count <= 0:
        print("(No grade counts > 0)")
        return

    scale = max(1.0, float(max_count) / float(max_width))

    # Header / legend
    print("ASCII HISTOGRAM (# = common to both; '+' = gained after rounding; '-' = lost after rounding)")
    if scale > 1.0:
        print(f"(Scaled: 1 char ≈ {scale:.2f} students; max bar width = {max_width})")

    # Determine label width for alignment (split base and modifier so modifiers align vertically)
    def _split_grade_label(g):
        s = str(g)
        if len(s) > 1 and s[-1] in ('+', '-'):
            return s[:-1], s[-1]
        return s, ' '

    label_parts = {g: _split_grade_label(g) for g in grades}
    base_w = max(len(base) for base, _ in label_parts.values())

    for g in grades:
        base, mod = label_parts[g]
        label = base.ljust(base_w) + mod

        un = int(u.get(g, 0))
        rd = int(r.get(g, 0))
        common = min(un, rd)
        gained = max(0, rd - un)
        lost = max(0, un - rd)

        # Compute bar lengths
        len_common = int(round(common / scale)) if common > 0 else 0
        len_gained = int(round(gained / scale)) if gained > 0 else 0
        len_lost = int(round(lost / scale)) if lost > 0 else 0

        # Ensure at least one char for non-zero components
        if common > 0 and len_common == 0:
            len_common = 1
        if gained > 0 and len_gained == 0:
            len_gained = 1
        if lost > 0 and len_lost == 0:
            len_lost = 1

        # Build bar: common '#', '+' for gained, '-' for lost
        if len_common >= max_width:
            bar = '#'*max_width
        else:
            remaining = max_width - len_common
            take_gained = min(len_gained, remaining)
            remaining -= take_gained
            take_lost = min(len_lost, remaining)
            bar = '#'*len_common + '+'*take_gained + '-'*take_lost

        # Pad bar to full width for consistent appearance
        bar = bar.ljust(max_width)

        print(f"{label} {str(un).rjust(3)} ({str(rd).rjust(3)}) |{bar}|")


if __name__ == '__main__':

    # Allow quick manual testing: expect two CSV-like files or simple JSON could be added later.
    print("Run this module from generate_gradebook (it provides the in-memory counts) or import print_grade_histogram.")
