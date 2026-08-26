"""Inspect a detailed grade calculation for one student."""


import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from grade_processing import load_data, process_grades, validation
from grade_processing.sid_utils import select_by_sid


def _first_available_value(row_df, column_names, default=0.0):
    """Return a scalar from the first available column in a single-row DataFrame."""

    for column_name in column_names:
        if column_name in row_df.columns and not row_df[column_name].empty:
            return row_df[column_name].values[0]
    return default


def inspect_single_student(student_sid):
    """

    Display a detailed grade calculation breakdown for a single student.
    """

    print("=" * 80)
    print(f"GRADE CALCULATION INSPECTION FOR STUDENT: {student_sid}")
    print("=" * 80)
    print()

    try:
        validation.validate_config()
    except ValueError as e:
        print(e)
        return

    # Load data
    roster_df = load_data.load_student_roster()
    student_info = select_by_sid(roster_df, student_sid)

    if student_info.empty:
        print(f"ERROR: Student {student_sid} not found in roster")
        return

    print(f"Student: {student_info['Student'].values[0]}")
    print(f"SIS User ID: {student_sid}")
    print()

    # Load all data
    attendance_df = load_data.load_attendance()
    pset_data = load_data.load_all_problem_sets()
    la_data = load_data.load_all_learning_assessments()

    # Apply missing-exam and missing-pset manual entries (if any) and write missing-exams and missing-psets sheets
    missing_exams_df, missing_psets_df = load_data.manage_missing_scores(la_data, pset_data, roster_df)
    rq_df = load_data.load_reading_quizzes()
    pset_subskills_df = load_data.load_problem_set_subskills()

    # Process grades
    pset_df = process_grades.process_all_psets(roster_df, pset_data)
    la_df = process_grades.process_all_las(roster_df, la_data)

    # Load extra credit CSV sources
    pset_ec_df, la_ec_df = load_data.load_extra_credit()
    category_scores_df = process_grades.calculate_category_scores(
        pset_df,
        la_df,
        attendance_df,
        rq_df,
        pset_subskills_df=pset_subskills_df,
        pset_ec_df=pset_ec_df,
        la_ec_df=la_ec_df,
    )
    overall_df = process_grades.calculate_overall_grade(category_scores_df)
    overall_df = process_grades.calculate_z_scores(overall_df)
    overall_df = process_grades.assign_letter_grades(overall_df)

    student_psets = select_by_sid(pset_df, student_sid)
    student_las = select_by_sid(la_df, student_sid)
    student_categories = select_by_sid(category_scores_df, student_sid)
    student_overall = select_by_sid(overall_df, student_sid)

    # Debug: show which columns are present for this student
    if config.DEBUG_LEVEL >= 2:
        try:
            print('\nDEBUG: student_psets columns: ' + ', '.join(student_psets.columns.tolist()))
        except Exception:
            print('\nDEBUG: student_psets columns: [unavailable]')
        try:
            print('DEBUG: student_las columns: ' + ', '.join(student_las.columns.tolist()))
        except Exception:
            print('DEBUG: student_las columns: [unavailable]')
        try:
            print('DEBUG: category_scores columns: ' + ', '.join(student_categories.columns.tolist()))
        except Exception:
            print('DEBUG: category_scores columns: [unavailable]')
        try:
            print('DEBUG: overall columns: ' + ', '.join(student_overall.columns.tolist()))
        except Exception:
            print('DEBUG: overall columns: [unavailable]')

    # Display problem sets
    print("PROBLEM SETS")
    print("-" * 40)
    for i in range(1, config.N_PROBLEM_SETS + 1):
        if f'ps{i}' in student_psets.columns and not student_psets.empty:
            original = student_psets[f'ps{i}'].values[0]
            revised = student_psets[f'ps{i}_revised'].values[0]
            max_pts = student_psets[f'ps{i}_max'].values[0]

            print(f"PS{i}:")
            if max_pts > 0:
                orig_norm = original / max_pts
                rev_norm = revised / max_pts
                print(f"  Original: {original:.2f}/{max_pts:.2f} (norm: {orig_norm:.3f}, {orig_norm*100:.2f}%)")
                print(f"  Revised:  {revised:.2f}/{max_pts:.2f} (norm: {rev_norm:.3f}, {rev_norm*100:.2f}%)")
            else:
                print(f"  Original: 0/0")
                print(f"  Revised:  0/0")
            print(f"  Benefit:  {revised - original:.2f} pts")

    # Show per-pset totals and normalized values for manual check
    if 'pset_total' in student_categories.columns:
        pset_total_orig = student_categories['pset_total'].values[0]
        pset_total_rev = student_categories['pset_total_revised'].values[0]
        pset_total_max = student_categories['pset_total_max'].values[0]
        print(f"\nPSet totals: original {pset_total_orig:.2f}/{pset_total_max:.2f}, revised {pset_total_rev:.2f}/{pset_total_max:.2f}")
        if pset_total_max > 0:
            unprorated = pset_total_rev / pset_total_max
            print(f"  Normalized (unprorated): {unprorated:.3f} ({unprorated*100:.2f}%)")
            pset_score_revised = student_categories['pset_revised'].values[0] if 'pset_revised' in student_categories.columns else 0.0
            print(f"  Normalized (after prorate): {pset_score_revised:.3f} ({pset_score_revised*100:.2f}%)")
    else:
        print("\nPSet totals not available in category scores")

    if 'pset' in student_categories.columns:
        pset_score_orig = student_categories['pset'].values[0]
        pset_score_rev = student_categories['pset_revised'].values[0] if 'pset_revised' in student_categories.columns else 0.0
        print(f"\nPSet Category Score:")
        print(f"  Original: {pset_score_orig*100:.2f}%")
        print(f"  Revised:  {pset_score_rev*100:.2f}%")
    else:
        print("\nPSet Category Score: not available")
    print()

    # Display learning assessments
    print("LEARNING ASSESSMENTS")
    print("-" * 40)
    print(f"Configured midterm LAs: {config.N_LEARNING_ASSESSMENTS}")
    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        if f'la{i}' in student_las.columns and not student_las.empty:
            original = student_las[f'la{i}'].values[0]
            revised = student_las[f'la{i}_revised'].values[0]
            max_pts = student_las[f'la{i}_max'].values[0]

            print(f"LA{i}:")
            if max_pts > 0:
                orig_norm = original / max_pts
                rev_norm = revised / max_pts
                print(f"  Original: {original:.2f}/{max_pts:.2f} (norm: {orig_norm:.3f}, {orig_norm*100:.2f}%)")
                print(f"  Revised:  {revised:.2f}/{max_pts:.2f} (norm: {rev_norm:.3f}, {rev_norm*100:.2f}%)")
            else:
                print(f"  Original: 0/0")
                print(f"  Revised:  0/0")
            print(f"  Benefit:  {revised - original:.2f} pts")

    if 'final' in student_las.columns and not student_las.empty:
        final_score = student_las['final'].values[0]
        final_max = student_las['final_max'].values[0]
        print(f"Final:")
        if final_max > 0:
            final_norm = final_score / final_max
            print(f"  Score: {final_score:.2f}/{final_max:.2f} (norm: {final_norm:.3f}, {final_norm*100:.2f}%)")
        else:
            print(f"  Score: 0/0")

    if not student_overall.empty and 'la' in student_overall.columns:
        la_score_orig = student_overall['la'].values[0]
        la_score_rev = student_overall['la_revised'].values[0] if 'la_revised' in student_overall.columns else 0.0
        print(f"\nLA Summary Aggregate:")
        print(f"  Original: {la_score_orig*100:.2f}%")
        print(f"  Revised:  {la_score_rev*100:.2f}%")
    else:
        print("\nLA Summary Aggregate: not available")
    print()

    # Display attendance
    print("ATTENDANCE")
    print("-" * 40)
    attendance_score = student_categories['attendance'].values[0] if 'attendance' in student_categories.columns else 0.0
    print(f"Score: {attendance_score*100:.2f}%")
    print()

    # Display reading quizzes
    print("READING QUIZZES")
    print("-" * 40)
    rq_score = student_categories['rq'].values[0] if 'rq' in student_categories.columns else 0.0
    print(f"Score: {rq_score*100:.2f}%")
    print()

    # Display overall grade
    # Show full category scores dict for manual verification (only at full debug)
    if not student_categories.empty and config.DEBUG_LEVEL >= 2:
        print('\nCATEGORY SCORES DETAIL')
        print('-' * 40)
        try:
            rec = student_categories.iloc[0].to_dict()
            for k, v in rec.items():
                if isinstance(v, float):

                    # Print normalized raw with 3 decimals for values in [0,1], otherwise 2 decimals
                    if 0.0 <= v <= 1.0:
                        print(f"  {k}: {v:.3f}")
                    else:
                        print(f"  {k}: {v:.2f}")
                else:
                    print(f"  {k}: {v}")
        except Exception:
            print('  [Unable to display category scores]')
    elif student_categories.empty:
        print('\nNo category scores found for this student')

    print("\nOVERALL GRADE CALCULATION")
    print("-" * 40)
    label_w = 20
    pset_score_val = student_categories['pset_revised'].values[0] if 'pset_revised' in student_categories.columns else 0.0
    print(f"{'Problem Sets:':{label_w}} {pset_score_val*100:6.2f}% × {config.WEIGHTS['problem_sets']:.2f} = {pset_score_val*config.WEIGHTS['problem_sets']*100:6.2f}%")
    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        col = f'la{i}_revised'
        w = config.WEIGHTS.get(f'la_{i}', 0.0)
        la_i_score = student_categories[col].values[0] if col in student_categories.columns else 0.0
        label = f"LA{i} (Midterm {i}):"
        print(f"{label:{label_w}} {la_i_score*100:6.2f}% × {w:.2f} = {la_i_score*w*100:6.2f}%")
    if 'final' in student_categories.columns and not student_categories.empty:
        w_final = config.WEIGHTS.get('final', 0.0)
        final_sc = student_categories['final'].values[0]
        print(f"{'Final:':{label_w}} {final_sc*100:6.2f}% × {w_final:.2f} = {final_sc*w_final*100:6.2f}%")
    la_total_weight = sum(config.WEIGHTS.get(f'la_{i}', 0.0) for i in range(1, config.N_LEARNING_ASSESSMENTS + 1)) + config.WEIGHTS.get('final', 0.0)
    la_score_val = student_overall['la_revised'].values[0] if not student_overall.empty and 'la_revised' in student_overall.columns else 0.0
    attendance_score_val = student_categories['attendance'].values[0] if 'attendance' in student_categories.columns else 0.0
    rq_score_val = student_categories['rq'].values[0] if 'rq' in student_categories.columns else 0.0
    print(f"{'LA Total Weight:':{label_w}} {la_total_weight:.2f}")
    print(f"{'LA Total:':{label_w}} {la_score_val*100:6.2f}% × {la_total_weight:.2f} = {la_score_val*la_total_weight*100:6.2f}%")
    print(f"{'Attendance:':{label_w}} {attendance_score_val*100:6.2f}% × {config.WEIGHTS['attendance']:.2f} = {attendance_score_val*config.WEIGHTS['attendance']*100:6.2f}%")
    print(f"{'Reading Quizzes:':{label_w}} {rq_score_val*100:6.2f}% × {config.WEIGHTS['reading_quizzes']:.2f} = {rq_score_val*config.WEIGHTS['reading_quizzes']*100:6.2f}%")
    print("-" * 40)

    if not student_overall.empty:
        overall_orig = student_overall['overall'].values[0]
        overall_rev = student_overall['overall_revised'].values[0]
        revision_benefit = student_overall['revision_benefit'].values[0]
        z_score = _first_available_value(student_overall, ('zscore_revised', 'zscore'))
        letter = student_overall['letter'].values[0]

        print(f"Overall (Original): {overall_orig*100:.2f}%")
        print(f"Overall (Revised):  {overall_rev*100:.2f}%")
        print(f"Revision Benefit:   {revision_benefit*100:+.2f}%")
        print(f"Z-Score:            {z_score:.3f}")
        print(f"Letter:       {letter}")
        print()
    else:
        print('\nNo overall grade found for this student')
        print()

if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        student_sid = sys.argv[1]

        # Optional second arg: debug level (integer). Accepts forms: N, --debug=N, -dN or -d N
        if len(sys.argv) > 2:
            arg = sys.argv[2]
            try:
                config.DEBUG_LEVEL = int(arg)
            except Exception:
                if arg.startswith('--debug='):
                    try:
                        config.DEBUG_LEVEL = int(arg.split('=',1)[1])
                    except Exception:
                        pass
                elif arg.startswith('-d'):
                    val = arg[2:]
                    if val:
                        try:
                            config.DEBUG_LEVEL = int(val)
                        except Exception:
                            pass
                    elif len(sys.argv) > 3:
                        try:
                            config.DEBUG_LEVEL = int(sys.argv[3])
                        except Exception:
                            pass
        inspect_single_student(student_sid)
    else:
        print("Usage: python tools\\inspect_student_grade.py <student_sid> [debug_level]")
        print("\nExample: python tools\\inspect_student_grade.py 12345678 1")
