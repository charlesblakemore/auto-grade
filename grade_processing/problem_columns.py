"""Helpers for matching Gradescope per-problem score columns."""

import re


_POINTS_PATTERN = re.compile(r"\((\d+(?:\.\d+)?)\s*pts\)", re.IGNORECASE)
_LABELED_PROBLEM_PATTERN = re.compile(
    r"\b(?:Problem|Question|Q)\s*#?\s*([0-9]+(?:\.[0-9]+)*[A-Za-z]?)\b",
    re.IGNORECASE,
)
_GRADESCOPE_PREFIX_PATTERN = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)*[A-Za-z]?)\s*:")
_BARE_PROBLEM_PATTERN = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)*[A-Za-z]?)\b")


def canonical_problem_identifier(problem_id):
    """Normalize a problem identifier for exact matching across exports."""
    text = str(problem_id).strip().lower()
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)*)([a-z]?)", text)
    if not match:
        return text

    number_part, suffix = match.groups()
    normalized_parts = []
    for part in number_part.split("."):
        normalized_parts.append(str(int(part)) if part.isdigit() else part)
    return ".".join(normalized_parts) + suffix


def extract_problem_identifier(column_name):
    """Return the problem identifier from a Gradescope score column, if any."""
    text = str(column_name)
    match = _GRADESCOPE_PREFIX_PATTERN.search(text)
    if match:
        return canonical_problem_identifier(match.group(1))

    match = _LABELED_PROBLEM_PATTERN.search(text)
    if match:
        return canonical_problem_identifier(match.group(1))

    match = _BARE_PROBLEM_PATTERN.search(text)
    if match:
        return canonical_problem_identifier(match.group(1))

    return None


def problem_points(column_name):
    """Return the point value declared in a Gradescope score column, if any."""
    match = _POINTS_PATTERN.search(str(column_name))
    if not match:
        return None
    return float(match.group(1))


def problem_score_column(columns, problem_num):
    """Find the Gradescope score column for one exact problem identifier."""
    target = canonical_problem_identifier(problem_num)
    for col in columns:
        if problem_points(col) is None:
            continue
        if extract_problem_identifier(col) == target:
            return col
    return None


def problem_score_columns(columns, problems):
    """Return relevant score columns for a list of parsed problem identifiers."""
    score_columns = []
    for problem_num, _ in problems:
        score_col = problem_score_column(columns, problem_num)
        if score_col is not None:
            score_columns.append(score_col)
    return score_columns


def parse_problems_from_columns(columns):
    """Parse problem identifiers and point values from Gradescope columns."""
    problems = []
    seen = set()
    for col in columns:
        total_points = problem_points(col)
        if total_points is None:
            continue

        problem_id = extract_problem_identifier(col)
        if problem_id is None:
            continue

        key = (problem_id, total_points)
        if key in seen:
            continue
        seen.add(key)
        problems.append((problem_id, total_points))

    return problems
