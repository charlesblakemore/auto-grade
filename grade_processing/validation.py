#!/usr/bin/env python3
"""Validate gradebook configuration before loading private data files."""

import sys
import os
import re

import config


def validate_config(config_module=config):
    """Validate settings that would otherwise fail later with less helpful errors."""
    errors = []

    def _is_number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def _check_nonnegative_int(name, value):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"{name} must be a nonnegative integer")

    def _check_fraction(
            name, value, *, allow_none=False, include_zero=True
        ):
        if allow_none and value is None:
            return
        if not _is_number(value):
            errors.append(f"{name} must be a number")
            return
        lower_ok = value >= 0 if include_zero else value > 0
        if not lower_ok or value > 1:
            left = "[0, 1]" if include_zero else "(0, 1]"
            errors.append(f"{name} must be in {left}")

    _check_nonnegative_int("N_PROBLEM_SETS", config_module.N_PROBLEM_SETS)
    _check_nonnegative_int("N_LEARNING_ASSESSMENTS", config_module.N_LEARNING_ASSESSMENTS)
    _check_nonnegative_int("N_READING_QUIZZES", config_module.N_READING_QUIZZES)
    _check_nonnegative_int("N_PSET_SUBSKILLS", config_module.N_PSET_SUBSKILLS)
    _check_nonnegative_int("ATTENDANCE_ACTIVITY_SHEET_COUNT", config_module.ATTENDANCE_ACTIVITY_SHEET_COUNT)
    _check_nonnegative_int("ATTENDANCE_ALLOWED_NON_GROUP_OR_BLANK", config_module.ATTENDANCE_ALLOWED_NON_GROUP_OR_BLANK)
    _check_nonnegative_int("OUTPUT_SCORE_DECIMAL_PLACES", config_module.OUTPUT_SCORE_DECIMAL_PLACES)

    _check_fraction("PSET_POINTS_BACK_FRACTION", config_module.PSET_POINTS_BACK_FRACTION)
    _check_fraction("PSET_SUBSKILLS_WEIGHT_FRACTION", config_module.PSET_SUBSKILLS_WEIGHT_FRACTION)
    _check_fraction("LA_POINTS_BACK_DEFAULT", config_module.LA_POINTS_BACK_DEFAULT)
    _check_fraction("Z_SCORE_THRESHOLD", config_module.Z_SCORE_THRESHOLD)
    _check_fraction("GRADE_ROUNDING_MARGIN", config_module.GRADE_ROUNDING_MARGIN)

    if not _is_number(config_module.REFLECTION_MAX_SCORE) or config_module.REFLECTION_MAX_SCORE <= 0:
        errors.append("REFLECTION_MAX_SCORE must be a positive number")

    for la_number, fraction in config_module.LA_POINTS_BACK_FRACTIONS.items():
        if not isinstance(la_number, int) or la_number < 1:
            errors.append("LA_POINTS_BACK_FRACTIONS keys must be positive integers")
        _check_fraction(f"LA_POINTS_BACK_FRACTIONS[{la_number!r}]", fraction)

    required_weights = (
        ["problem_sets", "final", "attendance", "reading_quizzes"] +
        [f"la_{i}" for i in range(1, config_module.N_LEARNING_ASSESSMENTS + 1)]
    )
    for key in required_weights:
        if key not in config_module.WEIGHTS:
            errors.append(f"WEIGHTS is missing required key {key!r}")
            continue
        value = config_module.WEIGHTS[key]
        if not _is_number(value) or value < 0:
            errors.append(f"WEIGHTS[{key!r}] must be a nonnegative number")

    for key in config_module.WEIGHTS:
        match = re.fullmatch(r"la_(\d+)", key)
        if match and int(match.group(1)) > config_module.N_LEARNING_ASSESSMENTS:
            errors.append(
                f"WEIGHTS contains {key!r}, but N_LEARNING_ASSESSMENTS is "
                f"{config_module.N_LEARNING_ASSESSMENTS}"
            )

    for la_number in config_module.LA_POINTS_BACK_FRACTIONS:
        if isinstance(la_number, int) and la_number > config_module.N_LEARNING_ASSESSMENTS:
            errors.append(
                f"LA_POINTS_BACK_FRACTIONS contains LA {la_number}, but "
                f"N_LEARNING_ASSESSMENTS is {config_module.N_LEARNING_ASSESSMENTS}"
            )

    numeric_weights = [value for value in config_module.WEIGHTS.values() if _is_number(value)]
    if not numeric_weights or sum(numeric_weights) <= 0:
        errors.append("At least one configured grade weight must be greater than 0")

    if not isinstance(config_module.PSET_SUBSKILLS_ENABLED, bool):
        errors.append("PSET_SUBSKILLS_ENABLED must be True or False")
    if config_module.PSET_SUBSKILLS_ENABLED:
        if config_module.N_PSET_SUBSKILLS <= 0:
            errors.append("N_PSET_SUBSKILLS must be greater than 0 when PSET_SUBSKILLS_ENABLED=True")
        if not isinstance(config_module.PSET_SUBSKILLS_ASSIGNMENT_PATTERN, str) or "{i}" not in config_module.PSET_SUBSKILLS_ASSIGNMENT_PATTERN:
            errors.append("PSET_SUBSKILLS_ASSIGNMENT_PATTERN must be a string containing '{i}'")

    allowed_prorate_keys = {"problem_sets", "problem_set_subskills", "attendance", "reading_quizzes"}
    for key, threshold in config_module.PRORATE_THRESHOLDS.items():
        if key not in allowed_prorate_keys:
            errors.append(f"PRORATE_THRESHOLDS has unsupported key {key!r}")
        _check_fraction(f"PRORATE_THRESHOLDS[{key!r}]", threshold, allow_none=True, include_zero=False)

    if not config_module.GRADE_CUTOFFS:
        errors.append("GRADE_CUTOFFS must contain at least one cutoff")
    previous_threshold = None
    seen_letters = set()
    for idx, cutoff in enumerate(config_module.GRADE_CUTOFFS):
        if not isinstance(cutoff, tuple) or len(cutoff) != 2:
            errors.append(f"GRADE_CUTOFFS[{idx}] must be a (threshold, letter) tuple")
            continue
        threshold, letter = cutoff
        _check_fraction(f"GRADE_CUTOFFS[{idx}][0]", threshold)
        if previous_threshold is not None and threshold >= previous_threshold:
            errors.append("GRADE_CUTOFFS must be in strictly descending threshold order")
        previous_threshold = threshold
        if not isinstance(letter, str) or not letter:
            errors.append(f"GRADE_CUTOFFS[{idx}][1] must be a nonempty string")
        elif letter in seen_letters:
            errors.append(f"GRADE_CUTOFFS contains duplicate letter {letter!r}")
        seen_letters.add(letter)

    required_paths = {
        "BASE_PATH": config_module.BASE_PATH,
        "CANVAS_PATH": config_module.CANVAS_PATH,
        "GRADESCOPE_PATH": config_module.GRADESCOPE_PATH,
        "OUTPUT_PATH": config_module.OUTPUT_PATH,
    }
    for name, path in required_paths.items():
        if not isinstance(path, str) or not path:
            errors.append(f"{name} must be a nonempty path string")
        elif not os.path.isdir(path):
            errors.append(f"{name} does not exist or is not a directory: {path}")

    for name in ("COURSE_PREFIX", "OUTPUT_FILENAME", "GRADESCOPE_MAIN_FILE"):
        value = getattr(config_module, name, None)
        if not isinstance(value, str) or not value:
            errors.append(f"{name} must be a nonempty string")

    if errors:
        message = "Invalid gradebook configuration:\n" + "\n".join(f"- {error}" for error in errors)
        raise ValueError(message)


def main():
    try:
        validate_config()
    except ValueError as e:
        print(e)
        return 1
    print("Configuration looks valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
