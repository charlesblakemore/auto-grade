"""

Core grade calculation functions.
"""


import pandas as pd
import numpy as np
import re
import config
from grade_processing.problem_columns import problem_score_column, problem_score_columns
from grade_processing.sid_utils import normalize_sid, sid_match_mask, sid_numeric_key, unique_index_map

MANUAL_MISSING_SCORE_COL = "__manual_missing_score__"


def _has_manual_missing_score(student_row):
    if MANUAL_MISSING_SCORE_COL not in student_row.columns:
        return False
    value = student_row[MANUAL_MISSING_SCORE_COL].values[0]
    return bool(value) if pd.notna(value) else False


def prorate_score(score, category):
    """Apply a configured pro-rate threshold to one normalized category score."""
    threshold = config.PRORATE_THRESHOLDS.get(category)
    if threshold is None:
        return score
    if score >= threshold:
        return 1.0
    return min(score / threshold, 1.0)


def _problem_set_weight_split():
    """Return effective (problem_set_weight, subskills_weight)."""
    problem_set_weight = config.WEIGHTS.get('problem_sets', 0.0)
    if not getattr(config, 'PSET_SUBSKILLS_ENABLED', False):
        return problem_set_weight, 0.0

    subskills_fraction = getattr(config, 'PSET_SUBSKILLS_WEIGHT_FRACTION', 0.0)
    subskills_weight = problem_set_weight * subskills_fraction
    return problem_set_weight - subskills_weight, subskills_weight


def _select_matching_row(df, sid_value, sid_column, preferred_score_columns=None):
    """Return one matching SID row, preferring the row with the most relevant scores."""
    if df is None or sid_column not in df.columns:
        return df.iloc[0:0] if df is not None else pd.DataFrame()

    rows = df.loc[sid_match_mask(df, sid_value, sid_column)]
    if len(rows) <= 1 or not preferred_score_columns:
        return rows

    score_columns = [col for col in preferred_score_columns if col in rows.columns]
    if not score_columns:
        return rows

    score_totals = rows[score_columns].apply(pd.to_numeric, errors='coerce').fillna(0).sum(axis=1)
    return rows.loc[[score_totals.idxmax()]]


def calculate_pset_revised_score(
        student_sid, pset_df, reflection_df, problems
    ):
    """

    Calculate revised problem set score for a single student.

    Parameters:
    - student_sid: Student's SID
    - pset_df: DataFrame with original scores
    - reflection_df: DataFrame with reflection scores (or None)
    - problems: List of (problem_number, total_points) tuples

    Returns:
    - Dictionary with 'original', 'revised', and 'max' scores
    """

    # Match by SID robustly (allow differing dtypes)
    if config.GRADESCOPE_SID_COL in pset_df.columns:
        mask = sid_match_mask(pset_df, student_sid, config.GRADESCOPE_SID_COL)
        student_row = pset_df.loc[mask]
    else:
        student_row = pset_df.iloc[0:0]

    if student_row.empty:
        return {'original': 0, 'revised': 0, 'max': 0}

    original_score = student_row[config.GRADESCOPE_TOTAL_COL].values[0]
    max_points = student_row[config.GRADESCOPE_MAX_COL].values[0]

    # If no reflection data, revised = original
    if reflection_df is None or reflection_df.empty:
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    reflection_score_columns = problem_score_columns(reflection_df.columns, problems)
    student_reflection = _select_matching_row(
        reflection_df,
        student_sid,
        config.GRADESCOPE_SID_COL,
        reflection_score_columns,
    )

    if student_reflection.empty:
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    # If no problems were parsed, fall back to original score
    if not problems:
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    # Calculate revised score
    revised_score = 0

    for problem_num, total_points in problems:

        # Find the column for this problem
        score_col = problem_score_column(pset_df.columns, problem_num)

        if score_col is None:
            continue

        problem_score = student_row[score_col].values[0]

        if total_points <= config.PSET_NO_REVISION_THRESHOLD:
            revised_score += problem_score
        else:

            # Find reflection column
            reflection_col = problem_score_column(reflection_df.columns, problem_num)

            if reflection_col is None:
                revised_score += problem_score
                continue

            reflection_score = student_reflection[reflection_col].values[0]

            # Calculate points back
            points_lost = total_points - problem_score
            points_back = config.PSET_POINTS_BACK_FRACTION * points_lost * (reflection_score / config.REFLECTION_MAX_SCORE)
            revised_score += problem_score + points_back

    return {'original': original_score, 'revised': revised_score, 'max': max_points}

def calculate_la_revised_score(
        student_sid, la_df, reflection_df, problems, la_number
    ):
    """

    Calculate revised learning assessment score for a single student.

    Parameters:
    - student_sid: Student's SID
    - la_df: DataFrame with original scores
    - reflection_df: DataFrame with reflection scores (or None)
    - problems: List of (problem_number, total_points) tuples
    - la_number: Which LA this is (for looking up points back fraction)

    Returns:
    - Dictionary with 'original', 'revised', and 'max' scores
    """

    # Match by SID robustly
    if config.GRADESCOPE_SID_COL in la_df.columns:
        student_row = la_df.loc[sid_match_mask(la_df, student_sid, config.GRADESCOPE_SID_COL)]
    else:
        student_row = la_df.iloc[0:0]

    if student_row.empty:
        return {'original': 0, 'revised': 0, 'max': 0}

    original_score = student_row[config.GRADESCOPE_TOTAL_COL].values[0]
    max_points = student_row[config.GRADESCOPE_MAX_COL].values[0]

    if _has_manual_missing_score(student_row):
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    # If no reflection data, revised = original
    if reflection_df is None or reflection_df.empty:
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    reflection_score_columns = problem_score_columns(reflection_df.columns, problems)
    student_reflection = _select_matching_row(
        reflection_df,
        student_sid,
        config.GRADESCOPE_SID_COL,
        reflection_score_columns,
    )

    if student_reflection.empty:
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    # Get points back fraction for this LA
    points_back_fraction = config.LA_POINTS_BACK_FRACTIONS.get(la_number, config.LA_POINTS_BACK_DEFAULT)

    # If no problems were parsed, fall back to original score
    if not problems:
        return {'original': original_score, 'revised': original_score, 'max': max_points}

    # Calculate revised score
    revised_score = 0

    for problem_num, total_points in problems:

        # Find the column for this problem
        score_col = problem_score_column(la_df.columns, problem_num)

        if score_col is None:
            continue

        problem_score = student_row[score_col].values[0]

        # Find reflection column
        reflection_col = problem_score_column(reflection_df.columns, problem_num)

        if reflection_col is None:
            revised_score += problem_score
            continue

        reflection_score = student_reflection[reflection_col].values[0]

        # Calculate points back
        points_lost = total_points - problem_score
        points_back = points_back_fraction * points_lost * (reflection_score / config.REFLECTION_MAX_SCORE)
        revised_score += problem_score + points_back

    return {'original': original_score, 'revised': revised_score, 'max': max_points}

def process_all_psets(roster_df, pset_data):
    """

    Process all problem sets for all students.

    Returns:
    - DataFrame with columns for each pset (original, revised, max)
    """

    results = pd.DataFrame()
    results['SIS User ID'] = roster_df['SIS User ID']

    for i in range(1, config.N_PROBLEM_SETS + 1):
        pset_key = f'pset_{i}'

        if pset_key not in pset_data:

            # No data for this pset yet
            results[f'ps{i}'] = 0.0
            results[f'ps{i}_revised'] = 0.0
            results[f'ps{i}_max'] = 0.0
            continue

        pset_df = pset_data[pset_key]
        reflection_df = pset_data.get(f'{pset_key}_reflection')
        problems = pset_data.get(f'{pset_key}_problems', [])

        # Calculate for each student
        for idx, row in roster_df.iterrows():
            sid = row['SIS User ID']
            scores = calculate_pset_revised_score(sid, pset_df, reflection_df, problems)

            results.loc[results['SIS User ID'] == sid, f'ps{i}'] = scores['original']
            results.loc[results['SIS User ID'] == sid, f'ps{i}_revised'] = scores['revised']
            results.loc[results['SIS User ID'] == sid, f'ps{i}_max'] = scores['max']

    return results

def process_all_las(roster_df, la_data):
    """

    Process all learning assessments for all students.

    Returns:
    - DataFrame with columns for each LA (original, revised, max) and final
    """

    results = pd.DataFrame()
    results['SIS User ID'] = roster_df['SIS User ID']

    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        la_key = f'la_{i}'

        if la_key not in la_data:

            # No data for this LA yet
            results[f'la{i}'] = 0.0
            results[f'la{i}_revised'] = 0.0
            results[f'la{i}_max'] = 0.0
            continue

        la_df = la_data[la_key]
        reflection_df = la_data.get(f'{la_key}_reflection')
        problems = la_data.get(f'{la_key}_problems', [])

        # Calculate for each student
        for idx, row in roster_df.iterrows():
            sid = row['SIS User ID']
            scores = calculate_la_revised_score(sid, la_df, reflection_df, problems, i)

            results.loc[results['SIS User ID'] == sid, f'la{i}'] = scores['original']
            results.loc[results['SIS User ID'] == sid, f'la{i}_revised'] = scores['revised']
            results.loc[results['SIS User ID'] == sid, f'la{i}_max'] = scores['max']

    # Process final exam (no revisions)
    if 'final' in la_data:
        final_df = la_data['final']

        for idx, row in roster_df.iterrows():
            sid = row['SIS User ID']

            # Match final by SID robustly
            if config.GRADESCOPE_SID_COL in final_df.columns:
                student_row = final_df.loc[sid_match_mask(final_df, sid, config.GRADESCOPE_SID_COL)]
            else:
                student_row = final_df.iloc[0:0]

            if not student_row.empty:
                results.loc[results['SIS User ID'] == sid, 'final'] = student_row[config.GRADESCOPE_TOTAL_COL].values[0]

                # If Max Points column exists use it, otherwise assume max==1 for normalized manual entries
                if config.GRADESCOPE_MAX_COL in student_row.columns:
                    results.loc[results['SIS User ID'] == sid, 'final_max'] = student_row[config.GRADESCOPE_MAX_COL].values[0]
                else:
                    results.loc[results['SIS User ID'] == sid, 'final_max'] = 1.0
            else:
                results.loc[results['SIS User ID'] == sid, 'final'] = 0.0
                results.loc[results['SIS User ID'] == sid, 'final_max'] = 0.0

        # Final has no revisions
        results['final_revised'] = results['final']

    return results


def parse_extra_credit_table(ec_df):
    """
    Parse an extra-credit CSV-style table (5th column = SIS ID; later columns have headers
    containing '(+X pts)' and rows contain TRUE/FALSE). Returns a DataFrame with columns
    ['SIS User ID', 'ec_sum'] or None if parsing fails or format is unsupported.
    """
    if ec_df is None:
        return None
    df = ec_df.copy()

    # Ensure SIS User ID exists; if missing, use the 5th column (index 4) per spec
    if 'SIS User ID' not in df.columns:
        if df.shape[1] >= 5:
            df['SIS User ID'] = df.iloc[:, 4]
        else:
            return None

    # Candidate extra-credit columns (exclude common ID columns)
    ec_candidate_cols = [c for c in df.columns if c not in ('Student', 'SIS User ID', 'SIS Login ID')]
    if not ec_candidate_cols:
        return None

    # Detect CSV-style TRUE/FALSE columns using header pattern '(+X pts)'
    pattern = re.compile(r'\(\+?\s*([0-9]+)\s*pts\)', re.IGNORECASE)
    ec_cols = [c for c in df.columns if pattern.search(str(c))]
    if not ec_cols:

        # No CSV-style extra-credit columns detected
        return None

    rows = []
    for _, row in df.iterrows():
        sid = row.get('SIS User ID')
        if pd.isna(sid):
            continue
        points = 0.0
        for col in ec_cols:
            header = str(col)
            m = pattern.search(header)
            if not m:
                continue
            pts = float(m.group(1))
            val = str(row[col]).strip().upper()
            if val == 'TRUE':
                points += pts
        rows.append({'SIS User ID': sid, 'ec_sum': points})
    return pd.DataFrame(rows)


def _map_by_sid(
        target_sids, source_df, value_col, default=0.0
    ):
    """Map source values onto target SIDs using the shared SID normalization rules."""
    if source_df is None or source_df.empty or value_col not in source_df.columns:
        return pd.Series(default, index=target_sids.index)

    source = source_df[['SIS User ID', value_col]].copy()
    source['SID_norm'] = source['SIS User ID'].apply(normalize_sid)
    source['SID_num'] = source['SIS User ID'].apply(sid_numeric_key)

    exact_index = unique_index_map(source['SID_norm'])
    numeric_index = unique_index_map(source['SID_num'])

    mapped = []
    for sid in target_sids:
        sid_norm = normalize_sid(sid)
        source_idx = exact_index.get(sid_norm)
        if source_idx is None:
            source_idx = numeric_index.get(sid_numeric_key(sid_norm))
        if source_idx is None:
            mapped.append(default)
        else:
            mapped.append(source.at[source_idx, value_col])

    return pd.Series(mapped, index=target_sids.index)


def _mean_canvas_category_score(target_sids, source_df, prorate_category):
    """Map normalized Canvas assignment columns to roster order and average them."""
    if source_df is None or source_df.empty:
        return pd.Series(0.0, index=target_sids.index)

    score_cols = [col for col in source_df.columns if col != 'SIS User ID']
    if not score_cols:
        return pd.Series(0.0, index=target_sids.index)

    mapped_scores = pd.DataFrame(index=target_sids.index)
    for col in score_cols:
        mapped_scores[col] = pd.to_numeric(
            _map_by_sid(target_sids, source_df, col, default=0.0),
            errors='coerce',
        ).fillna(0)

    return mapped_scores.mean(axis=1).apply(lambda s: prorate_score(s, prorate_category))


def calculate_category_scores(
        pset_df, la_df, attendance_df, rq_df, pset_subskills_df=None, pset_ec_df=None,
        la_ec_df=None
    ):
    """

    Calculate aggregate scores for each category.
    Accepts optional extra credit DataFrames for problem sets and LAs.

    Returns:
    - DataFrame with original and revised category scores
    """

    results = pd.DataFrame()
    results['SIS User ID'] = pset_df['SIS User ID']

    # PROBLEM SETS
    pset_original_cols = [col for col in pset_df.columns if col.startswith('ps') and not (col.endswith('_revised') or col.endswith('_max'))]
    pset_revised_cols = [col for col in pset_df.columns if col.startswith('ps') and col.endswith('_revised')]
    pset_max_cols = [col for col in pset_df.columns if col.startswith('ps') and col.endswith('_max')]

    if config.PSET_DROP_LOWEST and pset_original_cols:

        # Use normalized per-pset fractions (revised / max) to choose the pset to drop,
        # so psets with different max points are comparable.
        pset_orig_vals = pset_df[pset_original_cols].to_numpy(copy=True)
        pset_rev_vals = pset_df[pset_revised_cols].to_numpy(copy=True)
        pset_max_vals = pset_df[pset_max_cols].to_numpy(copy=True)

        # Compute normalized revised scores per pset; where max == 0 treat as 1.0 (ignore/drop never selected)
        with np.errstate(divide='ignore', invalid='ignore'):
            norm_vals = np.where(pset_max_vals > 0, pset_rev_vals / pset_max_vals, 1.0)

        for student_idx in range(norm_vals.shape[0]):
            if pset_max_vals[student_idx].sum() == 0:
                continue

            # Drop the lowest revised fraction because the policy should reflect
            # the score that actually counts after revisions.
            drop_idx = int(np.nanargmin(norm_vals[student_idx]))
            pset_orig_vals[student_idx, drop_idx] = 0.0
            pset_rev_vals[student_idx, drop_idx] = 0.0
            pset_max_vals[student_idx, drop_idx] = 0.0

        results['pset_total'] = pset_orig_vals.sum(axis=1)
        results['pset_total_revised'] = pset_rev_vals.sum(axis=1)
        results['pset_total_max'] = pset_max_vals.sum(axis=1)
    else:
        results['pset_total'] = pset_df[pset_original_cols].sum(axis=1)
        results['pset_total_revised'] = pset_df[pset_revised_cols].sum(axis=1)
        results['pset_total_max'] = pset_df[pset_max_cols].sum(axis=1)

    # Apply problem-set extra credit (added to totals after dropping lowest; caps at pset_total_max)
    if pset_ec_df is not None and not pset_ec_df.empty:
        parsed = parse_extra_credit_table(pset_ec_df)
        if parsed is not None and not parsed.empty:
            ec_series = _map_by_sid(results['SIS User ID'], parsed, 'ec_sum').fillna(0)

            # Apply extra credit only to revised totals; add before normalization and cap at pset_total_max
            results['pset_total_revised'] = (results['pset_total_revised'] + ec_series).clip(upper=results['pset_total_max'])

    # Avoid division by zero
    results['pset'] = results.apply(
        lambda row: row['pset_total'] / row['pset_total_max'] if row['pset_total_max'] > 0 else 0,
        axis=1
    )
    results['pset_revised'] = results.apply(
        lambda row: row['pset_total_revised'] / row['pset_total_max'] if row['pset_total_max'] > 0 else 0,
        axis=1
    )
    results['pset_revised'] = results['pset_revised'].apply(lambda s: prorate_score(s, 'problem_sets'))
    results['pset_subskills'] = _mean_canvas_category_score(
        results['SIS User ID'],
        pset_subskills_df,
        'problem_set_subskills',
    )

    # LEARNING ASSESSMENTS — normalize each LA to [0,1] individually, then weight into overall
    # Apply LA extra credit evenly across configured LAs that have loaded max scores.
    if la_ec_df is not None and not la_ec_df.empty:
        parsed = parse_extra_credit_table(la_ec_df)
        if parsed is not None and not parsed.empty:
            eligible_la_numbers = []
            for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
                rev_col = f'la{i}_revised'
                max_col = f'la{i}_max'
                if rev_col not in la_df.columns or max_col not in la_df.columns:
                    continue
                max_scores = pd.to_numeric(la_df[max_col], errors='coerce').fillna(0)
                if (max_scores > 0).any():
                    eligible_la_numbers.append(i)

            if eligible_la_numbers:
                ec_per_la = (
                    _map_by_sid(la_df['SIS User ID'], parsed, 'ec_sum').fillna(0)
                    / len(eligible_la_numbers)
                )

                for i in eligible_la_numbers:
                    rev_col = f'la{i}_revised'
                    max_col = f'la{i}_max'
                    la_df[rev_col] = (la_df[rev_col].fillna(0) + ec_per_la).clip(upper=la_df[max_col].fillna(0))

    la_total_weight = sum(
        config.WEIGHTS.get(f'la_{i}', 0.0) for i in range(1, config.N_LEARNING_ASSESSMENTS + 1)
    ) + config.WEIGHTS.get('final', 0.0)

    # Keep an LA display aggregate separate from the final overall calculation:
    # overall grades use each LA/final component with its own configured weight.
    la_contrib_original = pd.Series(0.0, index=results.index)
    la_contrib_revised = pd.Series(0.0, index=results.index)

    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        orig_col = f'la{i}'
        rev_col = f'la{i}_revised'
        max_col = f'la{i}_max'
        weight = config.WEIGHTS.get(f'la_{i}', 0.0)
        if orig_col not in la_df.columns:
            results[f'la{i}'] = 0.0
            results[f'la{i}_revised'] = 0.0
            continue
        norm_orig = (la_df[orig_col] / la_df[max_col].replace(0, float('nan'))).fillna(0)
        norm_rev = (la_df[rev_col] / la_df[max_col].replace(0, float('nan'))).fillna(0)
        results[f'la{i}'] = norm_orig.values
        results[f'la{i}_revised'] = norm_rev.values
        la_contrib_original += norm_orig.values * weight
        la_contrib_revised += norm_rev.values * weight

    if 'final' in la_df.columns:
        weight = config.WEIGHTS.get('final', 0.0)
        norm_orig = (la_df['final'] / la_df['final_max'].replace(0, float('nan'))).fillna(0)
        norm_rev = (la_df['final_revised'] / la_df['final_max'].replace(0, float('nan'))).fillna(0)
        results['final'] = norm_orig.values
        results['final_revised'] = norm_rev.values
        la_contrib_original += norm_orig.values * weight
        la_contrib_revised += norm_rev.values * weight
    else:
        results['final'] = 0.0
        results['final_revised'] = 0.0

    # Weighted average [0,1] across all LAs — for display only
    if la_total_weight > 0:
        results['la'] = (la_contrib_original / la_total_weight).values
        results['la_revised'] = (la_contrib_revised / la_total_weight).values
    else:
        results['la'] = 0.0
        results['la_revised'] = 0.0

    # ATTENDANCE
    # Map attendance SIDs to roster SIDs (handle sources that dropped leading zeros)
    att_df = attendance_df.copy()
    att_df['SIS User ID'] = att_df['SIS User ID'].astype(str).str.strip().str.replace(r'\\.0+$', '', regex=True)

    # Build numeric fallback map from roster (unique only)
    roster_sids = results['SIS User ID'].astype(str).str.strip().str.replace(r'\\.0+$', '', regex=True)
    numeric_map = {}
    for s in pd.unique(roster_sids):
        try:
            n = str(int(s))
        except Exception:
            continue
        if n in numeric_map:
            numeric_map[n] = None
        else:
            numeric_map[n] = s
    def _map_att_sid(x):
        if x in roster_sids.values:
            return x
        if re.fullmatch(r'\d+', x):
            key = str(int(x))
            m = numeric_map.get(key)
            if m:
                return m
        return x
    att_df['SIS User ID'] = att_df['SIS User ID'].apply(lambda v: _map_att_sid(v))

    # Expect the attendance workbook to use simplified 'attendance' column name
    # (update_attendance.py should write this). Do not perform fallbacks here.
    results = results.merge(att_df[['SIS User ID', 'attendance']], on='SIS User ID', how='left')
    results['attendance'] = results['attendance'].fillna(0)
    results['attendance'] = results['attendance'].apply(lambda s: prorate_score(s, 'attendance'))

    # READING QUIZZES
    results['rq'] = _mean_canvas_category_score(results['SIS User ID'], rq_df, 'reading_quizzes')

    return results

def calculate_overall_grade(category_scores_df):
    """

    Calculate overall grade using category weights.

    Returns:
    - DataFrame with overall scores (original and revised)
    """

    results = category_scores_df.copy()

    # Calculate weighted overall scores
    # Each LA's [0,1] score is multiplied by its individual weight from WEIGHTS
    la_contrib_original = pd.Series(0.0, index=results.index)
    la_contrib_revised = pd.Series(0.0, index=results.index)
    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        w = config.WEIGHTS.get(f'la_{i}', 0.0)
        if w > 0 and f'la{i}' in results.columns:
            la_contrib_original += results[f'la{i}'] * w
            la_contrib_revised += results[f'la{i}_revised'] * w
    w_final = config.WEIGHTS.get('final', 0.0)
    if w_final > 0 and 'final' in results.columns:
        la_contrib_original += results['final'] * w_final
        la_contrib_revised += results['final_revised'] * w_final

    weight_sum = sum(config.WEIGHTS.values())
    if weight_sum <= 0:
        raise ValueError("At least one configured grade weight must be greater than 0")

    pset_weight, pset_subskills_weight = _problem_set_weight_split()
    pset_subskills = results['pset_subskills'] if 'pset_subskills' in results.columns else 0.0

    # Dividing by the total configured weight lets users disable categories by
    # setting their weight to zero without editing this formula.
    results['overall'] = (
        results['pset'] * pset_weight +
        pset_subskills * pset_subskills_weight +
        la_contrib_original +
        results['attendance'] * config.WEIGHTS['attendance'] +
        results['rq'] * config.WEIGHTS['reading_quizzes']
    ) / weight_sum

    results['overall_revised'] = (
        results['pset_revised'] * pset_weight +
        pset_subskills * pset_subskills_weight +
        la_contrib_revised +
        results['attendance'] * config.WEIGHTS['attendance'] +
        results['rq'] * config.WEIGHTS['reading_quizzes']
    ) / weight_sum

    # Calculate revision benefit
    results['revision_benefit'] = results['overall_revised'] - results['overall']

    return results

def calculate_z_scores(overall_df):
    """

    Calculate revised-score z-scores excluding students below threshold.

    Returns:
    - DataFrame with z-score columns added
    """

    results = overall_df.copy()

    # The gradebook reports only the revised-score z-score. Use the generic
    # column name because the revised basis is implicit in the output docs.
    scores = results['overall_revised']
    valid_scores = scores[scores >= config.Z_SCORE_THRESHOLD]

    mean, std = 0.0, 0.0
    if len(valid_scores) > 1:
        mean = valid_scores.mean()
        std = valid_scores.std()

    if std > 0:
        results['zscore'] = (scores - mean) / std
    else:
        results['zscore'] = 0.0

    # Store mean and std for reference
    results['mean_excl_below50'] = mean
    results['std_excl_below50'] = std

    return results

def assign_letter_grades(overall_df):
    """

    Assign letter grades based on overall revised scores.
    Uses standard grading scale (can be modified).

    Returns:
    - DataFrame with letter grade column added
    """

    results = overall_df.copy()

    def get_base_letter(score):
        """Convert numeric score to base letter grade (no rounding)."""
        for threshold, letter in config.GRADE_CUTOFFS:
            if score >= threshold:
                return letter
        return config.GRADE_FLOOR

    results['letter'] = results['overall_revised'].apply(get_base_letter)

    # Compute rounded-up letter grade when within configured margin of a higher cutoff
    margin = getattr(config, 'GRADE_ROUNDING_MARGIN', 0.01)

    # Ensure cutoffs are in descending order
    cutoffs = sorted(config.GRADE_CUTOFFS, key=lambda x: x[0], reverse=True)

    def get_rounded_letter(score):

        # If already meets a cutoff, return base letter
        base = get_base_letter(score)

        # Find any higher cutoff within margin
        for threshold, letter in cutoffs:
            if score < threshold and (threshold - score) <= margin:
                return letter
        return base

    results['letter_round'] = results['overall_revised'].apply(get_rounded_letter)

    return results
