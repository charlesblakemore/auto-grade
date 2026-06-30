"""

Functions to load data from Canvas exports, Gradescope, and attendance files.
"""


import os

import pandas as pd
import numpy as np
import re
from datetime import datetime
import config
from grade_processing import debug_diagnostics
from grade_processing.problem_columns import parse_problems_from_columns
from grade_processing.sid_utils import normalize_sid, sid_match_mask, sid_numeric_key, unique_index_map

def find_most_recent_canvas_file():
    """

    Find the most recent Canvas export file based on datestring in filename.
    Expected format: *YYYY-MM-DDTTTTT*.csv
    """

    canvas_files = [f for f in os.listdir(config.CANVAS_PATH) if f.endswith('.csv')]

    if not canvas_files:
        raise FileNotFoundError(f"No CSV files found in {config.CANVAS_PATH}")

    # Parse datestrings from filenames
    file_dates = []
    for filename in canvas_files:

        # Look for pattern YYYY-MM-DDTHHMM
        match = re.search(r'(\d{4})-(\d{2})-(\d{2})T(\d{4})', filename)
        if match:
            year, month, day, time = match.groups()
            hour = int(time[:2])
            minute = int(time[2:])
            dt = datetime(int(year), int(month), int(day), hour, minute)
            file_dates.append((dt, filename))

    if not file_dates:

        # If no datestring found, just return the first file with a warning
        print(f"Warning: No datestring found in Canvas files. Using first file: {canvas_files[0]}")
        return os.path.join(config.CANVAS_PATH, canvas_files[0])

    # Sort by date and return most recent
    file_dates.sort(reverse=True)
    most_recent = file_dates[0][1]

    if config.DEBUG_LEVEL >= 1:
        print(f"Loading Canvas data from: {most_recent}")

    return os.path.join(config.CANVAS_PATH, most_recent)

def load_student_roster():
    """

    Load student roster from most recent Canvas export.
    Returns DataFrame with student identification information.
    """

    canvas_file = find_most_recent_canvas_file()

    # Read Canvas roster with string dtypes so SIDs keep any leading zeros
    df = pd.read_csv(canvas_file, dtype=str)

    # Extract only the ID columns we need
    roster_df = df[config.CANVAS_ID_COLUMNS].copy()

    # Remove any test students or empty rows
    roster_df = roster_df[roster_df['Student'] != config.CANVAS_TEST_STUDENT_NAME]
    roster_df = roster_df[roster_df['SIS User ID'].notna()]

    if config.DEBUG_LEVEL >= 1:
        print(f"Loaded {len(roster_df)} students from Canvas roster")

    return roster_df


def load_gradescope_main_export():
    """
    Load the main Gradescope grades export configured by GRADESCOPE_MAIN_FILE.
    """
    filepath = os.path.join(config.GRADESCOPE_PATH, config.GRADESCOPE_MAIN_FILE)

    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Gradescope main export not found: {filepath}")

    df = pd.read_csv(filepath, dtype=str)
    if config.GRADESCOPE_SID_COL in df.columns:
        df[config.GRADESCOPE_SID_COL] = df[config.GRADESCOPE_SID_COL].apply(normalize_sid)

    if config.DEBUG_LEVEL >= 1:
        print(f"Loaded Gradescope main export: {config.GRADESCOPE_MAIN_FILE}")

    return df


def build_gradescope_activity_attendance(roster_df=None):
    """
    Build attendance from activity-sheet submission timestamps in the main
    Gradescope export. Matching non-empty timestamps are treated as group
    submissions and receive full credit for that activity sheet.
    """
    if roster_df is None:
        roster_df = load_student_roster()

    gradescope_df = load_gradescope_main_export()
    if config.GRADESCOPE_SID_COL not in gradescope_df.columns:
        raise KeyError(f"Gradescope main export is missing column '{config.GRADESCOPE_SID_COL}'")

    source = pd.DataFrame()
    source['SIS User ID'] = gradescope_df[config.GRADESCOPE_SID_COL].apply(normalize_sid)

    activity_cols = []
    n_activity_sheets = getattr(config, 'ATTENDANCE_ACTIVITY_SHEET_COUNT', 0)
    pattern = getattr(config, 'ATTENDANCE_ACTIVITY_SHEET_PATTERN', 'Activity Sheet {i}')
    suffix = getattr(config, 'ATTENDANCE_ACTIVITY_SUBMISSION_TIME_SUFFIX', ' - Submission Time')

    for i in range(1, n_activity_sheets + 1):
        activity_label = pattern.format(i=i)
        submission_col = f"{activity_label}{suffix}"
        activity_output_col = f"as{i}"

        if submission_col not in gradescope_df.columns:
            if config.DEBUG_LEVEL >= 1:
                print(f"Warning: missing activity-sheet column in Gradescope main export: {submission_col}")
            continue

        submission_times = gradescope_df[submission_col].fillna('').astype(str).str.strip()
        is_empty = submission_times == ''

        # Gradescope group submissions share the same timestamp across group members.
        # Unique non-empty timestamps are treated as individual submissions.
        is_group_submission = submission_times.duplicated(keep=False) & (~is_empty)
        is_individual_submission = (~submission_times.duplicated(keep=False)) & (~is_empty)

        source[activity_output_col] = (
            np.where(is_group_submission, 2, 0) +
            np.where(is_individual_submission, 1, 0)
        )
        activity_cols.append(activity_output_col)

    allowed = getattr(config, 'ATTENDANCE_ALLOWED_NON_GROUP_OR_BLANK', 3)
    source['Non-Group/Blank Count'] = 0

    for idx in source.index:
        non_group_or_blank = 0
        for col in activity_cols:
            if source.at[idx, col] <= 1:
                non_group_or_blank += 1

                # The first configured number of individual/blank submissions are forgiven.
                # After that allowance is exhausted, they count as no attendance credit.
                source.at[idx, col] = 2 if non_group_or_blank <= allowed else 0
        source.at[idx, 'Non-Group/Blank Count'] = non_group_or_blank

    total_possible = 2.0 * len(activity_cols)
    if activity_cols:
        source['Total Present'] = source[activity_cols].sum(axis=1)
    else:
        source['Total Present'] = 0.0
    source['Total Possible'] = total_possible
    if total_possible > 0:
        source['attendance'] = (source['Total Present'] / total_possible).clip(0, 1)
    else:
        source['attendance'] = 0.0

    source['SID_norm'] = source['SIS User ID'].apply(normalize_sid)
    source['SID_num'] = source['SIS User ID'].apply(sid_numeric_key)

    # Build exact and numeric maps separately. Duplicate keys are mapped to None
    # by unique_index_map so ambiguous IDs are skipped rather than misassigned.
    exact_index = unique_index_map(source['SID_norm'])
    numeric_index = unique_index_map(source['SID_num'])

    id_cols = [c for c in ['Student', 'SIS User ID', 'SIS Login ID'] if c in roster_df.columns]
    result = roster_df[id_cols].copy()
    detail_cols = activity_cols + ['Non-Group/Blank Count', 'Total Present', 'Total Possible', 'attendance']
    for col in detail_cols:
        result[col] = 0.0

    for idx, row in result.iterrows():
        sid_norm = normalize_sid(row.get('SIS User ID'))
        source_idx = exact_index.get(sid_norm)
        if source_idx is None:
            source_idx = numeric_index.get(sid_numeric_key(sid_norm))
        if source_idx is None:
            continue
        result.loc[idx, detail_cols] = source.loc[source_idx, detail_cols].values

    result['attendance'] = pd.to_numeric(result['attendance'], errors='coerce').fillna(0).clip(0, 1)

    if config.DEBUG_LEVEL >= 1:
        print(f"Calculated automatic attendance from {len(activity_cols)} activity sheets")

    return result


def load_attendance():
    """

    Load attendance data from standalone Excel file.
    Supports the two-line header format created by update_attendance.py.
    """

    if getattr(config, 'ATTENDANCE_AUTO_FROM_GRADESCOPE', False):
        try:
            return build_gradescope_activity_attendance()
        except Exception as e:

            # Attendance should not prevent gradebook generation; callers get a
            # zeroed attendance column and a visible warning instead.
            print(f"Warning: Could not calculate automatic attendance from Gradescope: {e}")
            print("Creating empty attendance dataframe")
            roster = load_student_roster()
            attendance_df = pd.DataFrame()
            attendance_df['SIS User ID'] = roster['SIS User ID']
            attendance_df['attendance'] = 0.0
            return attendance_df

    if not os.path.exists(config.ATTENDANCE_FILE):
        print(f"Warning: Attendance file not found at {config.ATTENDANCE_FILE}")
        print("Creating empty attendance dataframe")
        roster = load_student_roster()
        attendance_df = pd.DataFrame()
        attendance_df['SIS User ID'] = roster['SIS User ID']
        attendance_df['attendance'] = 0.0
        return attendance_df

    # Try reading the two-line header (MultiIndex) format first
    try:
        attendance_multi = pd.read_excel(config.ATTENDANCE_FILE, header=[0, 1], sheet_name=config.SHEET_ATTENDANCE)
        if isinstance(attendance_multi.columns, pd.MultiIndex):

            # Find SIS User ID column tuple and attendance tuple
            sis_col = None
            att_col = None
            for col in attendance_multi.columns:
                if col[0] == 'SIS User ID':
                    sis_col = col
                if col[0] == 'attendance' or col[1] == 'attendance':
                    att_col = col
            if sis_col is not None and att_col is not None:
                df = pd.DataFrame()

                # Ensure SIS IDs are strings and remove trailing .0 artifacts but keep leading zeros
                df['SIS User ID'] = attendance_multi[sis_col].astype(str).str.strip().str.replace(r'\\.0+$', '', regex=True).values
                df['attendance'] = pd.to_numeric(attendance_multi[att_col], errors='coerce').fillna(0).values
                if config.DEBUG_LEVEL >= 1:
                    print(f"Loaded attendance data for {len(df)} students (multi-header)")
                return df
    except Exception:
        pass

    # If the sheet does not contain 'attendance', return zeros (user should run update_attendance.py)
    if config.DEBUG_LEVEL >= 1:
        print(f"Attendance sheet missing 'attendance' column; returning zeroed attendance for {config.ATTENDANCE_FILE}")
    roster = load_student_roster()
    attendance_df = pd.DataFrame({'SIS User ID': roster['SIS User ID'], 'attendance': 0.0})
    return attendance_df

def load_gradescope_assignment(filename, assignment_type='pset', number=None):
    """

    Load a single Gradescope assignment export.

    Parameters:
    - filename: name of the CSV file
    - assignment_type: 'pset', 'la', or 'final'
    - number: assignment number (for naming purposes)

    Returns:
    - DataFrame with student scores
    """

    filepath = os.path.join(config.GRADESCOPE_PATH, filename)

    if not os.path.exists(filepath):
        if config.DEBUG_LEVEL >= 1:
            print(f"File not found: {filename}")
        return None

    df = pd.read_csv(filepath)

    # Ensure SID column is treated as a string and normalized (preserve leading zeros from source)
    if config.GRADESCOPE_SID_COL in df.columns:
        df[config.GRADESCOPE_SID_COL] = df[config.GRADESCOPE_SID_COL].astype(str).str.strip().str.replace(r'\\.0+$', '', regex=True)
    df = df.fillna(0)

    if config.DEBUG_LEVEL >= 1:
        print(f"Loaded {filename}")

    return df

def parse_problems_from_gradescope(df):
    """

    Parse problem numbers and point values from Gradescope DataFrame columns.

    Returns:
    - List of tuples: [(problem_number, total_points), ...]
    """

    return parse_problems_from_columns(df.columns)

def load_all_problem_sets():
    """

    Load all problem set scores and reflections/revisions.

    Returns:
    - Dictionary with keys: 'pset_{i}', 'pset_{i}_reflection', 'pset_{i}_problems'
    """

    pset_data = {}

    for i in range(1, config.N_PROBLEM_SETS + 1):

        # Load main problem set
        pset_file = config.PSET_PATTERN.format(i=i)
        pset_df = load_gradescope_assignment(pset_file, 'pset', i)

        if pset_df is not None:
            pset_data[f'pset_{i}'] = pset_df
            pset_data[f'pset_{i}_problems'] = parse_problems_from_gradescope(pset_df)

            # Load reflection/revision
            reflection_file = config.PSET_REFLECTION_PATTERN.format(i=i)
            reflection_df = load_gradescope_assignment(reflection_file, 'pset', i)
            pset_data[f'pset_{i}_reflection'] = reflection_df

    return pset_data

def load_all_learning_assessments():
    """

    Load all learning assessment scores and reflections/revisions.

    Returns:
    - Dictionary with keys: 'la_{i}', 'la_{i}_reflection', 'la_{i}_problems', 'final'
    """

    la_data = {}

    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):

        # Load main LA
        la_file = config.LA_PATTERN.format(i=i)
        la_df = load_gradescope_assignment(la_file, 'la', i)

        if la_df is not None:
            la_data[f'la_{i}'] = la_df
            la_data[f'la_{i}_problems'] = parse_problems_from_gradescope(la_df)

            # Load reflection/revision
            reflection_file = config.LA_REFLECTION_PATTERN.format(i=i)
            reflection_df = load_gradescope_assignment(reflection_file, 'la', i)
            la_data[f'la_{i}_reflection'] = reflection_df

    # Load final exam if it exists
    final_df = load_gradescope_assignment(config.FINAL_PATTERN, 'final')
    if final_df is not None:
        la_data['final'] = final_df
        la_data['final_problems'] = parse_problems_from_gradescope(final_df)

    return la_data

def _find_canvas_assignment_column(columns, assignment_name):
    """
    Return the Canvas export column for an assignment name.

    Canvas may append an internal assignment id, e.g. "RQ1 (123456)".
    Prefer exact matches, then compare labels after removing Canvas ids and
    mild punctuation/spacing differences so "RQ 1" also matches
    "RQ1 (123456)", and "Problem Set 1: Sub-skills" also matches
    "Problem Set 1 Subskills (123456)".
    """
    if assignment_name in columns:
        return assignment_name

    target = _canonical_canvas_assignment_label(assignment_name)
    matches = [
        col for col in columns
        if _canonical_canvas_assignment_label(col) == target
    ]

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        print(f"Warning: Multiple Canvas columns match assignment {assignment_name!r}; skipping")
    return None


def _canonical_canvas_assignment_label(value):
    """Normalize one Canvas assignment label for conservative fuzzy matching."""
    label = re.sub(r"\s*\(\d+\)\s*$", "", str(value).strip())
    return re.sub(r"[^a-z0-9]+", "", label.lower())


def _find_canvas_export_column_header_row(raw, points_possible_row_idx):
    """Find the Canvas assignment-name header row above Points Possible."""
    required = {'student', 'sis user id'}

    for idx in range(points_possible_row_idx - 1, -1, -1):
        labels = {
            str(value).strip().lower()
            for value in raw.iloc[idx].tolist()
            if not pd.isna(value)
        }
        if required.issubset(labels):
            return idx

    return points_possible_row_idx - 1


def _load_canvas_normalized_assignments(
        *, enabled, count, assignment_pattern, result_prefix, category_label,
        disabled_message
    ):
    """
    Load normalized Canvas assignment scores using the Points Possible row.
    Scores are normalized to [0, 1] using the Points Possible row.

    Returns:
    - DataFrame with columns ['SIS User ID', '<result_prefix>_1', ...], or None
    """

    if not enabled:
        print(disabled_message)
        return None

    canvas_file = find_most_recent_canvas_file()

    # Read raw to locate the "Points Possible" header row
    raw = pd.read_csv(canvas_file, header=None, dtype=str)

    header_row_idx = None
    for idx, row in raw.iterrows():
        cell = str(row.iloc[0]).strip().lower()
        if cell == 'points possible':
            header_row_idx = idx
            break

    if header_row_idx is None:
        print("Warning: Could not find 'Points Possible' row in Canvas export")
        return None

    column_header_row_idx = _find_canvas_export_column_header_row(raw, header_row_idx)
    col_names = raw.iloc[column_header_row_idx].tolist()
    max_points_row = raw.iloc[header_row_idx].tolist()
    data_rows = raw.iloc[header_row_idx + 1:].reset_index(drop=True)
    data_rows.columns = col_names

    # Build max_points lookup from the Points Possible row
    max_points = {col_names[j]: max_points_row[j] for j in range(len(col_names))}

    assignment_col_map = {}  # output label -> canvas column name
    for i in range(1, count + 1):
        col_name = assignment_pattern.format(i=i)
        canvas_col = _find_canvas_assignment_column(data_rows.columns, col_name)
        if canvas_col is not None:
            assignment_col_map[f'{result_prefix}_{i}'] = canvas_col

    if not assignment_col_map:
        print(f"Warning: No {category_label} columns found in Canvas export")
        return None

    # Filter out test students and missing SIS IDs
    df = data_rows.copy()
    df = df[df['Student'] != config.CANVAS_TEST_STUDENT_NAME]
    df = df[df['SIS User ID'].notna()]

    result = pd.DataFrame()

    # Normalize SIS IDs to strings (remove trailing .0 artifacts) but keep leading zeros
    result['SIS User ID'] = df['SIS User ID'].astype(str).str.strip().str.replace(r'\\.0+$', '', regex=True).values

    for output_label, canvas_col in assignment_col_map.items():
        mp_raw = max_points.get(canvas_col, 0)
        try:
            mp = float(mp_raw)
        except (ValueError, TypeError):
            mp = 0.0

        raw_scores = pd.to_numeric(df[canvas_col], errors='coerce').fillna(0)

        if mp > 0:
            normalized = (raw_scores / mp).clip(0, 1)
        else:
            normalized = pd.Series([0.0] * len(raw_scores))

        result[output_label] = normalized.values

    result = result.fillna(0)

    if config.DEBUG_LEVEL >= 1:
        print(f"Loaded {len(assignment_col_map)} {category_label} columns for {len(result)} students")

    return result


def load_reading_quizzes():
    """

    Load reading quiz scores from most recent Canvas export.
    Scores are normalized to [0, 1] using the Points Possible row.

    Returns:
    - DataFrame with columns ['SIS User ID', 'rq_1', ..., 'rq_N'], or None
    """

    return _load_canvas_normalized_assignments(
        enabled=config.RQ_ENABLED,
        count=config.N_READING_QUIZZES,
        assignment_pattern=config.RQ_ASSIGNMENT_PATTERN,
        result_prefix='rq',
        category_label='Reading Quiz',
        disabled_message="Info: Reading quizzes are disabled (RQ_ENABLED=False)",
    )


def load_problem_set_subskills():
    """
    Load problem-set sub-skill scores from the most recent Canvas export.

    Each detected sub-skill assignment is normalized by its Canvas Points
    Possible value; the category score is calculated later as an equal-weight
    mean across detected assignments.
    """

    return _load_canvas_normalized_assignments(
        enabled=getattr(config, 'PSET_SUBSKILLS_ENABLED', False),
        count=getattr(config, 'N_PSET_SUBSKILLS', 0),
        assignment_pattern=getattr(config, 'PSET_SUBSKILLS_ASSIGNMENT_PATTERN', 'Problem Set {i}: Sub-skills'),
        result_prefix='pset_subskill',
        category_label='Problem Set Sub-skills',
        disabled_message="Info: Problem Set Sub-skills are disabled (PSET_SUBSKILLS_ENABLED=False)",
    )


def load_extra_credit():
    """
    Load extra credit CSV files configured in config.PSET_EXTRA_CREDIT_CSV
    and config.LA_EXTRA_CREDIT_CSV. Returns (pset_df, la_df), where each is a
    DataFrame or None.
    """
    pset_df = None
    la_df = None
    pset_source = None
    la_source = None

    def optional_csv_path(value):
        if value is None:
            return None
        if isinstance(value, str) and value.strip().lower() in ('', 'none', 'null'):
            return None
        return value

    # Try CSVs first
    pset_csv = optional_csv_path(getattr(config, 'PSET_EXTRA_CREDIT_CSV', None))
    if pset_csv:
        if os.path.exists(pset_csv):
            try:
                pset_df = pd.read_csv(pset_csv, dtype=str)
                pset_source = f"csv:{pset_csv}"
                if config.DEBUG_LEVEL >= 1:
                    print(f"Loaded problem-set extra credit CSV: {pset_csv}")
            except Exception as e:
                if config.DEBUG_LEVEL >= 1:
                    print(f"Failed to load pset extra credit CSV {pset_csv}: {e}")
                pset_df = None
        else:
            if config.DEBUG_LEVEL >= 1:
                print(f"PSet extra credit CSV not found at configured path: {pset_csv}")

    la_csv = optional_csv_path(getattr(config, 'LA_EXTRA_CREDIT_CSV', None))
    if la_csv:
        if os.path.exists(la_csv):
            try:
                la_df = pd.read_csv(la_csv, dtype=str)
                la_source = f"csv:{la_csv}"
                if config.DEBUG_LEVEL >= 1:
                    print(f"Loaded LA extra credit CSV: {la_csv}")
            except Exception as e:
                if config.DEBUG_LEVEL >= 1:
                    print(f"Failed to load la extra credit CSV {la_csv}: {e}")
                la_df = None
        else:
            if config.DEBUG_LEVEL >= 1:
                print(f"LA extra credit CSV not found at configured path: {la_csv}")

    # Extra credit is CSV-only.
    if pset_df is None and la_df is None:
        if config.DEBUG_LEVEL >= 1 and (pset_csv or la_csv):
            print(f"Extra credit CSVs not found at configured paths: {pset_csv}, {la_csv}")
        return None, None

    # Ensure SIS User ID exists in loaded tables; Gradescope "Export Evaluations"
    # usually puts it in the fifth column, but older/manual exports may require
    # a roster merge or length-based fallback.
    roster = load_student_roster()
    def ensure_sid(df):
        if df is None:
            return None
        df = df.copy()
        if 'SIS User ID' not in df.columns:

            # If 5th column contains SIS ID per spec, use it
            if df.shape[1] >= 5:
                df['SIS User ID'] = df.iloc[:, 4]
            elif 'Student' in df.columns:
                df = roster[['Student', 'SIS User ID']].merge(df, on='Student', how='left')
            else:
                if len(df) == len(roster):
                    df['SIS User ID'] = roster['SIS User ID'].values
        return df

    pset_df = ensure_sid(pset_df)
    la_df = ensure_sid(la_df)

    if config.DEBUG_LEVEL >= 1:
        print(f"Loaded extra credit sources (pset: {pset_df is not None} [{pset_source}], la: {la_df is not None} [{la_source}])")

    return pset_df, la_df


def _missing_exams_columns():
    cols = ['SIS User ID', 'Student'] + [f'LA{i}' for i in range(1, config.N_LEARNING_ASSESSMENTS + 1)] + ['Final']
    return cols


def _missing_exams_output_columns():
    """Columns written to the missing-exams sheet, including review-only suggestions."""
    cols = ['SIS User ID', 'Student']
    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        cols.extend([f'LA{i}', f'LA{i} Replacement'])
    cols.append('Final')
    return cols


def _missing_pset_columns():
    cols = ['SIS User ID', 'Student'] + [f'PS{i}' for i in range(1, config.N_PROBLEM_SETS + 1)]
    return cols


def _norm_series(sr):
    """Normalize SID-like Series values consistently for workbook merging."""
    return sr.apply(normalize_sid)


def _student_row(source_df, sid):
    """Return the row(s) matching sid, or an empty DataFrame with source columns."""
    if source_df is None:
        return pd.DataFrame()
    mask = sid_match_mask(source_df, sid, config.GRADESCOPE_SID_COL)
    return source_df.loc[mask]


def _missing_cell_value(source_df, sid):
    """Return (cell_value, is_missing) for one assignment/student pair."""
    if source_df is None:
        return pd.NA, False

    row = _student_row(source_df, sid)
    if row.empty:
        return 'MISSING', True

    total = row[config.GRADESCOPE_TOTAL_COL].values[0]
    try:
        return ('MISSING', True) if pd.isna(total) or float(total) == 0 else (pd.NA, False)
    except Exception:
        return 'MISSING', True


def _is_missing_marker(value):
    return pd.notna(value) and str(value).strip().upper() == 'MISSING'


def _normalized_assignment_scores(source_df):
    """Return normalized nonzero assignment scores indexed by normalized SID."""
    required_cols = {
        config.GRADESCOPE_SID_COL,
        config.GRADESCOPE_TOTAL_COL,
    }
    if source_df is None or not required_cols.issubset(source_df.columns):
        return pd.Series(dtype=float)

    df = source_df.copy()
    df['SID_norm'] = _norm_series(df[config.GRADESCOPE_SID_COL])
    totals = pd.to_numeric(df[config.GRADESCOPE_TOTAL_COL], errors='coerce')
    max_points = _assignment_max_points(df)

    with np.errstate(divide='ignore', invalid='ignore'):
        normalized = totals / max_points

    normalized = normalized.replace([np.inf, -np.inf], np.nan)
    already_normalized = totals.where(totals.between(0, 1, inclusive='both'))
    normalized = normalized.fillna(already_normalized)
    valid = normalized.notna() & (normalized > 0)
    scores = pd.Series(normalized[valid].values, index=df.loc[valid, 'SID_norm'], dtype=float)
    return scores.groupby(level=0).first()


def _normalized_revised_la_scores(la_data, la_number):
    """Return normalized revised LA scores where revision inputs are available."""
    key = f'la_{la_number}'
    la_df = la_data.get(key) if isinstance(la_data, dict) else None
    if la_df is None or config.GRADESCOPE_SID_COL not in la_df.columns:
        return pd.Series(dtype=float)

    if config.GRADESCOPE_TOTAL_COL not in la_df.columns:
        return pd.Series(dtype=float)

    la_for_revision = la_df.copy()
    max_points = _assignment_max_points(la_for_revision)
    if config.GRADESCOPE_MAX_COL not in la_for_revision.columns:
        la_for_revision[config.GRADESCOPE_MAX_COL] = max_points
    else:
        la_for_revision[config.GRADESCOPE_MAX_COL] = pd.to_numeric(
            la_for_revision[config.GRADESCOPE_MAX_COL],
            errors='coerce',
        ).fillna(max_points)

    if la_for_revision[config.GRADESCOPE_MAX_COL].isna().all():
        return _normalized_assignment_scores(la_df)

    try:
        from grade_processing import process_grades
    except Exception:
        return _normalized_assignment_scores(la_df)

    reflection_df = la_data.get(f'{key}_reflection') if isinstance(la_data, dict) else None
    problems = la_data.get(f'{key}_problems', []) if isinstance(la_data, dict) else []
    rows = []

    for _, row in la_for_revision.iterrows():
        sid = row.get(config.GRADESCOPE_SID_COL)
        sid_norm = normalize_sid(sid)
        try:
            scores = process_grades.calculate_la_revised_score(
                sid,
                la_for_revision,
                reflection_df,
                problems,
                la_number,
            )
            max_score = float(scores.get('max', np.nan))
            revised_score = float(scores.get('revised', np.nan))
        except Exception:
            max_score = pd.to_numeric(pd.Series([row.get(config.GRADESCOPE_MAX_COL)]), errors='coerce').iloc[0]
            revised_score = pd.to_numeric(pd.Series([row.get(config.GRADESCOPE_TOTAL_COL)]), errors='coerce').iloc[0]

        if pd.notna(max_score) and max_score > 0 and pd.notna(revised_score):
            normalized = revised_score / max_score
        else:
            normalized = pd.NA

        if pd.notna(normalized) and normalized > 0:
            rows.append((sid_norm, float(normalized)))

    if not rows:
        return pd.Series(dtype=float)

    scores = pd.Series([score for _, score in rows], index=[sid for sid, _ in rows], dtype=float)
    return scores.groupby(level=0).first()


def _assignment_max_points(source_df):
    max_points = pd.Series(np.nan, index=source_df.index, dtype=float)
    if config.GRADESCOPE_MAX_COL in source_df.columns:
        max_points = pd.to_numeric(source_df[config.GRADESCOPE_MAX_COL], errors='coerce')

    max_points = max_points.where(max_points > 0)
    fallback = _assignment_max_from_problem_columns(source_df)
    if fallback is not None and fallback > 0:
        max_points = max_points.fillna(fallback)
    return max_points


def _assignment_max_from_problem_columns(source_df):
    total = 0.0
    found_points = False
    for col in source_df.columns:
        points_match = re.search(r'\((\d+\.?\d*)\s*pts\)', str(col))
        if points_match:
            total += float(points_match.group(1))
            found_points = True
    return total if found_points else None


def _score_stats(scores):
    if scores.empty:
        return {'mean': pd.NA, 'std': pd.NA}

    mean = float(scores.mean())
    std = float(scores.std(ddof=1)) if len(scores) > 1 else np.nan
    if pd.isna(std) or std <= 0:
        std = pd.NA
    return {'mean': mean, 'std': std}


def _replacement_exam_keys():
    keys = [f'la_{i}' for i in range(1, config.N_LEARNING_ASSESSMENTS + 1)]
    keys.append('final')
    return keys


def _exam_score_context(la_data):
    scores_by_key = {}
    stats_by_key = {}
    for key in _replacement_exam_keys():
        if key.startswith('la_'):
            try:
                la_number = int(key.split('_', 1)[1])
            except Exception:
                la_number = None
            scores = (
                _normalized_revised_la_scores(la_data, la_number)
                if la_number is not None
                else _normalized_assignment_scores(la_data.get(key))
            )
        else:
            scores = _normalized_assignment_scores(la_data.get(key))
        scores_by_key[key] = scores
        stats_by_key[key] = _score_stats(scores)
    return scores_by_key, stats_by_key


def _valid_stat(value):
    return pd.notna(value)


def _score_for_sid(scores, sid_norm):
    if sid_norm in scores.index:
        return scores.loc[sid_norm]

    sid_num = sid_numeric_key(sid_norm)
    if sid_num is None:
        return pd.NA

    numeric_matches = [
        idx for idx in scores.index
        if sid_numeric_key(idx) == sid_num
    ]
    if len(numeric_matches) == 1:
        return scores.loc[numeric_matches[0]]
    return pd.NA


def _replacement_score_for_missing_la(sid_norm, la_number, scores_by_key, stats_by_key):
    target_key = f'la_{la_number}'
    target_stats = stats_by_key.get(target_key, {})
    target_mean = target_stats.get('mean', pd.NA)
    target_std = target_stats.get('std', pd.NA)
    if not (_valid_stat(target_mean) and _valid_stat(target_std)):
        return pd.NA

    future_keys = [f'la_{i}' for i in range(la_number + 1, config.N_LEARNING_ASSESSMENTS + 1)]
    future_keys.append('final')

    zscores = []
    for key in future_keys:
        source_stats = stats_by_key.get(key, {})
        source_mean = source_stats.get('mean', pd.NA)
        source_std = source_stats.get('std', pd.NA)
        source_scores = scores_by_key.get(key, pd.Series(dtype=float))
        if not (_valid_stat(source_mean) and _valid_stat(source_std)):
            continue
        source_score = _score_for_sid(source_scores, sid_norm)
        if pd.isna(source_score):
            continue
        zscores.append((float(source_score) - float(source_mean)) / float(source_std))

    if not zscores:
        return pd.NA

    replacement = float(target_mean) + float(target_std) * float(np.mean(zscores))
    return min(max(replacement, 0.0), 1.0)


def _missing_exam_source_sets(missing_exams_df):
    exact_missing = set()
    numeric_missing = set()
    if missing_exams_df.empty or 'SIS User ID' not in missing_exams_df.columns:
        return exact_missing, numeric_missing

    df = missing_exams_df.copy()
    df['SID_norm'] = _norm_series(df['SIS User ID'])
    for _, row in df.iterrows():
        sid_norm = row['SID_norm']
        sid_num = sid_numeric_key(sid_norm)
        for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
            if _is_missing_marker(row.get(f'LA{i}')):
                exact_missing.add((sid_norm, i))
                if sid_num is not None:
                    numeric_missing.add((sid_num, i))
    return exact_missing, numeric_missing


def _source_scan_had_missing_la(row, la_number, exact_missing, numeric_missing):
    sid_norm = row.get('SID_norm')
    if pd.isna(sid_norm):
        sid_norm = normalize_sid(row.get('SIS User ID'))
    if (sid_norm, la_number) in exact_missing:
        return True

    sid_num = sid_numeric_key(sid_norm)
    return sid_num is not None and (sid_num, la_number) in numeric_missing


def _la_score_needs_replacement(row, la_number, la_data, exact_missing=None, numeric_missing=None):
    """Return True when the workbook row represents a missing midterm LA score."""
    exact_missing = exact_missing or set()
    numeric_missing = numeric_missing or set()

    if _source_scan_had_missing_la(row, la_number, exact_missing, numeric_missing):
        return True
    if _is_missing_marker(row.get(f'LA{la_number}')):
        return True

    sid = row.get('SIS User ID')
    sid_norm = row.get('SID_norm')
    for candidate_sid in (sid_norm, sid):
        if pd.isna(candidate_sid):
            continue
        _, missing = _missing_cell_value(la_data.get(f'la_{la_number}'), candidate_sid)
        if missing:
            return True
    return False


def _missing_exam_stats_rows(stats_by_key):
    output_cols = _missing_exams_output_columns()
    rows = []

    for stat_key, label in [('mean', 'class_mean'), ('std', 'class_std')]:
        row = {'SIS User ID': label, 'Student': label}
        for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
            row[f'LA{i}'] = stats_by_key.get(f'la_{i}', {}).get(stat_key, pd.NA)
        row['Final'] = stats_by_key.get('final', {}).get(stat_key, pd.NA)
        rows.append(row)

    return pd.DataFrame(rows, columns=output_cols)


def _build_missing_exams_output(filtered_exams, la_data, exact_missing=None, numeric_missing=None):
    scores_by_key, stats_by_key = _exam_score_context(la_data)
    output = filtered_exams.copy()
    output['SID_norm'] = _norm_series(output['SIS User ID']) if 'SIS User ID' in output.columns else pd.Series(dtype=object)

    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        replacement_col = f'LA{i} Replacement'
        output[replacement_col] = output.apply(
            lambda row: _replacement_score_for_missing_la(row['SID_norm'], i, scores_by_key, stats_by_key)
            if _la_score_needs_replacement(row, i, la_data, exact_missing, numeric_missing)
            else pd.NA,
            axis=1,
        )

    output = output.drop(columns=['SID_norm'], errors='ignore')
    output = output.reindex(columns=_missing_exams_output_columns())
    stats_rows = _missing_exam_stats_rows(stats_by_key)
    rows = stats_rows.to_dict('records') + output.to_dict('records')
    return pd.DataFrame(rows, columns=_missing_exams_output_columns())


def _roster_sid_maps(roster_df):
    """Build normalized-SID maps to printable student names and original IDs."""
    roster_norm = roster_df.copy()
    roster_norm['SID_norm'] = _norm_series(roster_norm['SIS User ID'])
    student_map = dict(zip(roster_norm['SID_norm'], roster_norm['Student']))
    original_map = dict(zip(roster_norm['SID_norm'], roster_norm['SIS User ID'].astype(str)))

    # Add numeric-string fallbacks only when unambiguous.
    for sid_norm, student, original in zip(
        roster_norm['SID_norm'],
        roster_norm['Student'],
        roster_norm['SIS User ID'].astype(str),
    ):
        try:
            numeric_key = str(int(sid_norm))
        except Exception:
            continue
        if numeric_key in student_map:
            if student_map[numeric_key] != student:
                student_map.pop(numeric_key, None)
                original_map.pop(numeric_key, None)
        else:
            student_map[numeric_key] = student
            original_map[numeric_key] = original

    return student_map, original_map


def _attach_student_names(df, student_map):
    """Add SID_norm and fill Student from the roster map."""
    df = df.copy()
    df['SID_norm'] = _norm_series(df['SIS User ID'])
    if 'Student' not in df.columns:
        df['Student'] = df['SID_norm'].map(student_map).fillna(pd.NA)
    else:
        df['Student'] = df['Student'].fillna(df['SID_norm'].map(student_map))
    return df


def _detect_missing_exams(la_data, roster_df):
    exam_cols = _missing_exams_columns()
    rows = []

    for sid in roster_df['SIS User ID']:
        row = {'SIS User ID': sid}
        row_missing = False

        for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
            value, missing = _missing_cell_value(la_data.get(f'la_{i}'), sid)
            row[f'LA{i}'] = value
            row_missing = row_missing or missing

        value, missing = _missing_cell_value(la_data.get('final'), sid)
        row['Final'] = value
        row_missing = row_missing or missing

        if row_missing:
            rows.append(row)

    return pd.DataFrame(rows, columns=exam_cols)


def _detect_missing_psets(pset_data, roster_df):
    pset_cols = _missing_pset_columns()
    rows = []

    for sid in roster_df['SIS User ID']:
        row = {'SIS User ID': sid}
        row_missing = False

        for i in range(1, config.N_PROBLEM_SETS + 1):
            source_df = pset_data.get(f'pset_{i}') if isinstance(pset_data, dict) else None
            value, missing = _missing_cell_value(source_df, sid)
            row[f'PS{i}'] = value
            row_missing = row_missing or missing

        if row_missing:
            rows.append(row)

    return pd.DataFrame(rows, columns=pset_cols)


def _read_existing_missing_workbook(
        missing_file, sheet_exams, sheet_psets, exam_cols, pset_cols
    ):
    if not os.path.exists(missing_file):
        return pd.DataFrame(columns=exam_cols), pd.DataFrame(columns=pset_cols)

    try:
        existing_exams = pd.read_excel(missing_file, sheet_name=sheet_exams, dtype=object)
    except Exception:
        existing_exams = pd.DataFrame(columns=exam_cols)

    try:
        existing_psets = pd.read_excel(missing_file, sheet_name=sheet_psets, dtype=object)
    except Exception:
        existing_psets = pd.DataFrame(columns=pset_cols)

    return existing_exams, existing_psets


def _ensure_columns(df, columns):
    df = df.copy()
    for col in columns:
        if col not in df.columns:
            df[col] = pd.NA
    return df


def _zero_placeholders_to_na(df, columns):
    for col in columns:
        if col in df.columns:
            df[col] = df[col].apply(
                lambda x: pd.NA
                if pd.notna(x) and str(x).strip() in ('0', '0.0', '0.00', '0.0000')
                else x
            )


def _merge_missing_sheet(new_df, existing_df, columns):
    """Preserve manual entries while refreshing current missing-score rows."""
    existing_df = _ensure_columns(existing_df, columns)
    existing_df['SIS User ID'] = existing_df['SIS User ID'].astype(str)
    existing_df['SID_norm'] = _norm_series(existing_df['SIS User ID'])

    new_df = new_df.copy()
    new_df['SIS User ID'] = new_df['SIS User ID'].astype(str)
    new_df['SID_norm'] = _norm_series(new_df['SIS User ID'])

    score_cols = columns[2:]
    _zero_placeholders_to_na(existing_df, score_cols)

    existing_idx = existing_df.set_index('SID_norm')
    existing_idx[score_cols] = existing_idx[score_cols].astype(object)
    for sid, new_row in new_df.set_index('SID_norm').iterrows():
        if sid in existing_idx.index:
            for col in score_cols:
                if pd.isna(existing_idx.at[sid, col]) and not pd.isna(new_row.get(col, pd.NA)):
                    existing_idx.at[sid, col] = new_row.get(col, pd.NA)
        else:
            cols_to_set = [col for col in score_cols if col in existing_idx.columns]
            existing_idx.loc[sid, cols_to_set] = [new_row.get(col, pd.NA) for col in cols_to_set]

    return existing_idx.loc[existing_idx.index.isin(new_df['SID_norm'])].reset_index()


def _restore_printable_ids(
        df, columns, student_map, original_map
    ):
    if 'SID_norm' not in df.columns:
        return df[[col for col in columns if col in df.columns]]

    df = df.copy()
    df['SIS User ID'] = df['SID_norm'].map(original_map).fillna(df.get('SIS User ID', df['SID_norm']))
    df['Student'] = df['SID_norm'].map(student_map).fillna(df.get('Student', pd.NA))
    return df[[col for col in columns if col in df.columns]]


def _coerce_manual_score(value):
    if pd.isna(value):
        return None
    try:
        value = float(value)
    except Exception:
        return None
    if 0 <= value <= 1:
        return value
    print(f"Warning: manual missing-score entry {value} ignored; enter normalized values from 0 to 1")
    return None


def _first_assignment_max(source_df):
    if source_df is None or config.GRADESCOPE_MAX_COL not in source_df.columns:
        return None

    for value in source_df[config.GRADESCOPE_MAX_COL].dropna():
        try:
            return float(value)
        except Exception:
            return value
    return None


def _manual_score_to_raw(value, max_points):
    try:
        maxp = float(max_points)
        if maxp > 0:
            return float(value) * maxp
    except Exception:
        pass
    return value


def _upsert_manual_assignment_score(
        source_df, sid_for_row, sid_for_match, value, marker_col=None
    ):
    """Apply one manual score to a Gradescope-like assignment table."""
    value = _coerce_manual_score(value)
    if value is None:
        return source_df

    if source_df is None:
        source_df = pd.DataFrame(columns=[
            config.GRADESCOPE_SID_COL,
            config.GRADESCOPE_TOTAL_COL,
            config.GRADESCOPE_MAX_COL,
        ])
    if config.GRADESCOPE_MAX_COL not in source_df.columns:
        source_df[config.GRADESCOPE_MAX_COL] = pd.NA
    if marker_col is not None and marker_col not in source_df.columns:
        source_df[marker_col] = False

    if config.GRADESCOPE_SID_COL in source_df.columns:
        mask = sid_match_mask(source_df, sid_for_match, config.GRADESCOPE_SID_COL)
        matches = source_df.index[mask].tolist()
    else:
        matches = []

    if matches:
        student_max = source_df.loc[matches[0], config.GRADESCOPE_MAX_COL]
        source_df.at[matches[0], config.GRADESCOPE_TOTAL_COL] = _manual_score_to_raw(value, student_max)
        if marker_col is not None:
            source_df.at[matches[0], marker_col] = True
        return source_df

    assignment_max = _first_assignment_max(source_df)
    raw_value = _manual_score_to_raw(value, assignment_max)
    new_row = {config.GRADESCOPE_SID_COL: sid_for_row, config.GRADESCOPE_TOTAL_COL: raw_value}
    if assignment_max is None:
        if 0 <= value <= 1:
            new_row[config.GRADESCOPE_MAX_COL] = 1.0
    else:
        new_row[config.GRADESCOPE_MAX_COL] = assignment_max
    if marker_col is not None:
        new_row[marker_col] = True
    return pd.concat([source_df, pd.DataFrame([new_row])], ignore_index=True)


def _manual_row_sids(row):
    sid = row.get('SIS User ID')
    sid_norm = row.get('SID_norm') if 'SID_norm' in row.index else None
    if pd.isna(sid_norm) or sid_norm is None:
        sid_norm = normalize_sid(sid)
    return sid, str(sid_norm)


def _apply_manual_exam_entries(filtered_exams, la_data):
    from grade_processing import process_grades

    for _, row in filtered_exams.iterrows():
        sid, sid_norm = _manual_row_sids(row)

        for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
            key = f'la_{i}'
            updated = _upsert_manual_assignment_score(
                la_data.get(key),
                sid,
                sid_norm,
                row.get(f'LA{i}'),
                marker_col=process_grades.MANUAL_MISSING_SCORE_COL,
            )
            if updated is not None:
                la_data[key] = updated

        updated = _upsert_manual_assignment_score(
            la_data.get('final'),
            sid,
            sid_norm,
            row.get('Final'),
        )
        if updated is not None:
            la_data['final'] = updated


def _apply_manual_pset_entries(filtered_psets, pset_data):
    for _, row in filtered_psets.iterrows():
        sid, sid_norm = _manual_row_sids(row)

        for i in range(1, config.N_PROBLEM_SETS + 1):
            key = f'pset_{i}'
            source_df = pset_data.get(key) if isinstance(pset_data, dict) else None
            updated = _upsert_manual_assignment_score(
                source_df,
                sid,
                sid_norm,
                row.get(f'PS{i}'),
            )
            if updated is not None:
                pset_data[key] = updated


def _apply_missing_scores_column_widths(ws):
    """Auto-size missing-scores columns using the gradebook width cap."""
    max_column_width = getattr(config, 'EXCEL_MAX_COLUMN_WIDTH', 50)

    for column in ws.columns:
        max_length = 0
        column_letter = column[0].column_letter

        for cell in column:
            try:
                value = '' if cell.value is None else str(cell.value)
                max_length = max(max_length, len(value))
            except Exception:
                pass

        ws.column_dimensions[column_letter].width = min(max_length + 2, max_column_width)


def _decimal_number_format():
    decimals = getattr(config, 'OUTPUT_SCORE_DECIMAL_PLACES', 4)
    return '0' if decimals == 0 else '0.' + ('#' * decimals)


def _round_missing_scores_output(df, columns, decimals=4, stat_rows_only=False):
    """Round calculated missing-score workbook values before writing."""
    df = df.copy()
    if stat_rows_only:
        row_mask = df['SIS User ID'].isin(['class_mean', 'class_std'])
    else:
        row_mask = pd.Series(True, index=df.index)

    for col in columns:
        if col not in df.columns:
            continue
        df.loc[row_mask, col] = df.loc[row_mask, col].apply(
            lambda value: round(float(value), decimals)
            if pd.notna(value) and isinstance(value, (int, float, np.integer, np.floating))
            else value
        )
    return df


def manage_missing_scores(la_data, pset_data, roster_df):
    """
    Create or update the missing-exams workbook listing students who have a score of 0 on any LA or the final,
    and a separate sheet for missing problem sets. Preserves manual entries already present and applies them
    to la_data and pset_data for grade calculation.
    Returns a tuple (missing_exams_df, missing_psets_df) that were written.
    """

    # This function has three phases:
    # 1. detect current missing scores,
    # 2. merge with any existing manual override workbook,
    # 3. write valid manual numeric entries back into la_data/pset_data in place.

    exam_cols = _missing_exams_columns()
    pset_cols = _missing_pset_columns()
    missing_exams_new_df = _detect_missing_exams(la_data, roster_df)
    missing_psets_new_df = _detect_missing_psets(pset_data, roster_df)
    replacement_la_data = {
        key: value.copy() if hasattr(value, 'copy') else value
        for key, value in la_data.items()
    } if isinstance(la_data, dict) else la_data
    roster_map_norm_to_student, roster_map_norm_to_original = _roster_sid_maps(roster_df)
    missing_exams_new_df = _attach_student_names(missing_exams_new_df, roster_map_norm_to_student)
    missing_psets_new_df = _attach_student_names(missing_psets_new_df, roster_map_norm_to_student)
    source_missing_exact, source_missing_numeric = _missing_exam_source_sets(missing_exams_new_df)

    missing_file = getattr(config, 'MISSING_SCORES_FILE', None)
    sheet_exams = getattr(config, 'MISSING_EXAMS_SHEET', 'Missing Exams')
    sheet_psets = getattr(config, 'MISSING_PSETS_SHEET', 'Missing Problem Sets')

    if missing_file is None:
        if config.DEBUG_LEVEL >= 1:
            print('Missing exams file not configured; skipping missing-exams management')
        return missing_exams_new_df, missing_psets_new_df

    existing_exams, existing_psets = _read_existing_missing_workbook(
        missing_file, sheet_exams, sheet_psets, exam_cols, pset_cols
    )
    filtered_exams = _merge_missing_sheet(missing_exams_new_df, existing_exams, exam_cols)
    filtered_psets = _merge_missing_sheet(missing_psets_new_df, existing_psets, pset_cols)
    filtered_exams = _restore_printable_ids(
        filtered_exams, exam_cols, roster_map_norm_to_student, roster_map_norm_to_original
    )
    filtered_psets = _restore_printable_ids(
        filtered_psets, pset_cols, roster_map_norm_to_student, roster_map_norm_to_original
    )

    _apply_manual_exam_entries(filtered_exams, la_data)
    _apply_manual_pset_entries(filtered_psets, pset_data)

    # Ensure IDs are strings to avoid Excel showing decimals like 12345.0
    filtered_exams['SIS User ID'] = filtered_exams['SIS User ID'].astype(str)
    filtered_psets['SIS User ID'] = filtered_psets['SIS User ID'].astype(str)

    exams_output = _build_missing_exams_output(
        filtered_exams,
        replacement_la_data,
        source_missing_exact,
        source_missing_numeric,
    )
    exam_stat_cols = []
    exam_replacement_cols = []
    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        exam_stat_cols.append(f'LA{i}')
        exam_replacement_cols.append(f'LA{i} Replacement')
    exam_stat_cols.append('Final')
    exams_output = _round_missing_scores_output(exams_output, exam_replacement_cols)
    exams_output = _round_missing_scores_output(exams_output, exam_stat_cols, stat_rows_only=True)

    # Write filtered back to the Excel file (preserving only students with missing exams/psets)
    try:
        with pd.ExcelWriter(missing_file, engine='openpyxl') as writer:
            exams_output.to_excel(writer, sheet_name=sheet_exams, index=False)
            filtered_psets.to_excel(writer, sheet_name=sheet_psets, index=False)
    except Exception as e:
        if config.DEBUG_LEVEL >= 1:
            print(f"Warning: failed to write missing scores file {missing_file}: {e}")
        return filtered_exams, filtered_psets

    # Post-process workbook to set widths and score formats for readability.
    try:
        import openpyxl
        wb = openpyxl.load_workbook(missing_file)

        # Helper to apply numeric format to a list of column headers
        def _apply_numeric_format(ws, col_names, fmt=None):
            if fmt is None:
                fmt = _decimal_number_format()
            header_cells = list(ws[1])
            header_map = {cell.value: idx+1 for idx, cell in enumerate(header_cells)}
            for col_name in col_names:
                if col_name in header_map:
                    col_idx = header_map[col_name]
                    for row in range(2, ws.max_row + 1):
                        cell = ws.cell(row=row, column=col_idx)

                        # Only apply format; don't coerce values
                        try:
                            if cell.value is not None:
                                cell.number_format = fmt
                        except Exception:
                            pass

        # Format exams sheet (LA and Final columns)
        if sheet_exams in wb.sheetnames:
            ws = wb[sheet_exams]
            exam_number_cols = []
            for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
                exam_number_cols.extend([f'LA{i}', f'LA{i} Replacement'])
            exam_number_cols.append('Final')
            _apply_numeric_format(ws, exam_number_cols)
            _apply_missing_scores_column_widths(ws)

        # Format psets sheet (PS columns)
        if sheet_psets in wb.sheetnames:
            ws = wb[sheet_psets]
            pset_number_cols = [f'PS{i}' for i in range(1, config.N_PROBLEM_SETS + 1)]
            _apply_numeric_format(ws, pset_number_cols)
            _apply_missing_scores_column_widths(ws)

        wb.save(missing_file)
    except Exception as e:
        if config.DEBUG_LEVEL >= 1:
            print(f"Warning: failed to post-format missing scores file {missing_file}: {e}")

    # Debugging info to help trace zeroing bug
    if config.DEBUG_LEVEL >= 2:
        try:
            print(f"DEBUG: missing_exams_new_df rows: {len(missing_exams_new_df)}")
            print(f"DEBUG: existing_exams rows: {len(existing_exams)}")
            print(f"DEBUG: filtered_exams rows: {len(filtered_exams)}")
            print(f"DEBUG: missing_psets_new_df rows: {len(missing_psets_new_df)}")
            print(f"DEBUG: existing_psets rows: {len(existing_psets)}")
            print(f"DEBUG: filtered_psets rows: {len(filtered_psets)}")
        except Exception as e:
            print(f"DEBUG: error reporting missing-scores sizes: {e}")

        debug_diagnostics.print_mapping_diagnostics(
            "la_data_after_manual_entries",
            la_data,
            score_columns=[config.GRADESCOPE_TOTAL_COL, config.GRADESCOPE_MAX_COL],
            id_column=config.GRADESCOPE_SID_COL,
        )
        debug_diagnostics.print_mapping_diagnostics(
            "pset_data_after_manual_entries",
            pset_data,
            score_columns=[config.GRADESCOPE_TOTAL_COL, config.GRADESCOPE_MAX_COL],
            id_column=config.GRADESCOPE_SID_COL,
        )

    if config.DEBUG_LEVEL >= 1:
        print(f"Missing scores file updated: {missing_file} (exams: {len(filtered_exams)}, psets: {len(filtered_psets)})")

    return filtered_exams, filtered_psets
