"""

Main script to generate the complete gradebook Excel file.
Run this script to produce the final gradebook.
"""


import os
import sys

import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

import config
from grade_processing import debug_diagnostics, load_data, process_grades, validation


def _is_numbered_la_score_column(name):
    """Return True for normalized category columns such as la1 or la2_revised."""
    if not isinstance(name, str) or not name.startswith('la'):
        return False
    suffix = name[2:]
    if suffix.endswith('_revised'):
        suffix = suffix[:-len('_revised')]
    return suffix.isdigit()


def _category_score_columns(columns):
    normalized_score_cols = {
        'pset', 'pset_revised', 'pset_subskills',
        'attendance', 'rq',
        'la', 'la_revised',
        'final', 'final_revised',
    }
    return [
        c for c in columns
        if c in normalized_score_cols or _is_numbered_la_score_column(c)
    ]


def _learning_assessment_score_columns(columns):
    return [
        c for c in columns
        if _is_numbered_la_score_column(c) or c in ('final', 'final_revised')
    ]


def round_scores(df, extra_score_cols=None):
    df = df.copy()
    decimals = getattr(config, 'OUTPUT_SCORE_DECIMAL_PLACES', 4) + 1

    # Round only score-like columns for workbook readability; raw source/ID
    # columns stay untouched unless the caller marks additional normalized
    # score columns for a specific output sheet.
    score_cols = [
        c for c in df.columns
        if (
            c.endswith('_revised') or
            c in ('revision_benefit', 'overall', 'pset', 'pset_subskills', 'la', 'attendance', 'rq')
        )
    ]
    if extra_score_cols:
        score_cols.extend(extra_score_cols)

    for c in dict.fromkeys(score_cols):
        if c in df.columns:
            df[c] = df[c].round(decimals)
    return df


def _decimal_number_format():
    decimals = getattr(config, 'OUTPUT_SCORE_DECIMAL_PLACES', 4)
    return '0' if decimals == 0 else '0.' + ('0' * decimals)


def create_summary_sheet(roster_df, overall_df):
    """

    Create the main summary sheet with all key information.
    """

    # Merge all data
    summary = roster_df.copy()
    summary = summary.merge(overall_df, on='SIS User ID', how='left')

    # Select and order columns
    summary_cols = [
        'Student', 'SIS User ID', 'SIS Login ID', 'Section',
        'overall', 'overall_revised',
        'letter', 'letter_round',
        'zscore',
        'la', 'la_revised',
        'pset', 'pset_revised',
        'pset_subskills',
        'attendance', 'rq',
        'revision_benefit'
    ]

    summary = summary[[col for col in summary_cols if col in summary.columns]]

    return summary

def create_pset_detail_sheet(roster_df, pset_df):
    """

    Create detailed problem set sheet with individual PS scores.
    """

    detail = roster_df[['Student', 'SIS User ID']].copy()
    detail = detail.merge(pset_df, on='SIS User ID', how='left')

    return detail

def create_la_detail_sheet(roster_df, la_df):
    """

    Create detailed learning assessment sheet.
    """

    detail = roster_df[['Student', 'SIS User ID']].copy()
    detail = detail.merge(la_df, on='SIS User ID', how='left')

    return detail

def format_excel_sheet(ws, title):
    """

    Apply formatting to an Excel worksheet.
    """

    # Header formatting
    header_fill = PatternFill(start_color=config.EXCEL_HEADER_COLOR, end_color=config.EXCEL_HEADER_COLOR, fill_type='solid')
    header_font = Font(bold=True, color='FFFFFF')

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')

    # Freeze top row
    ws.freeze_panes = 'A2'

    # Summary sheets: apply sane fixed widths and number formats to avoid extreme column sizes
    try:
        from openpyxl.utils import get_column_letter
        is_summary = title in (config.SHEET_SUMMARY, config.SHEET_SUMMARY_SORTED)
        if is_summary:

            # Summary sheets are meant for scanning, so use stable widths rather
            # than auto-sizing from occasional long names or section labels.
            # Preferred fixed widths (chars)
            fixed_widths = {
                'Student': 30,
                'SIS User ID': 10,
                'SIS Login ID': 10,
                'Section': 17,
                'overall': 8,
                'overall_revised': 10,
                'letter': 8,
                'letter_round': 8,
                'zscore': 10,
                'la': 8,
                'la_revised': 10,
                'pset': 8,
                'pset_revised': 10,
                'pset_subskills': 14,
                'attendance': 12,
                'rq': 10,
                'revision_benefit': 12
            }
            percent_cols = set([
                'overall', 'overall_revised',
                'la', 'la_revised',
                'pset', 'pset_revised', 'pset_subskills',
                'attendance', 'rq', 'revision_benefit',
            ])
            z_cols = set(['zscore'])
            number_format = _decimal_number_format()

            header_names = [cell.value for cell in ws[1]]
            for idx, name in enumerate(header_names, start=1):
                col_letter = get_column_letter(idx)

                # Apply fixed width if known, else default to header length + 2
                name_str = '' if name is None else str(name)
                if name in fixed_widths:

                    # Ensure the width is at least large enough to show the header text
                    w = max(fixed_widths[name], min((len(name_str) + 2), config.EXCEL_MAX_COLUMN_WIDTH))
                else:
                    w = min((len(name_str) + 2), config.EXCEL_MAX_COLUMN_WIDTH)
                ws.column_dimensions[col_letter].width = w

                # Apply number formats for numeric columns (assume values in [0,1])
                if name in percent_cols:
                    for row in ws.iter_rows(min_row=2, min_col=idx, max_col=idx, max_row=ws.max_row):
                        for cell in row:
                            try:

                                # Only set format for numeric cells.
                                if isinstance(cell.value, (int, float)):
                                    cell.number_format = number_format
                            except Exception:
                                pass
                elif name in z_cols:
                    for row in ws.iter_rows(min_row=2, min_col=idx, max_col=idx, max_row=ws.max_row):
                        for cell in row:
                            try:
                                if isinstance(cell.value, (int, float)):
                                    cell.number_format = number_format
                            except Exception:
                                pass

            # Done formatting summary sheet
            return
    except Exception:

        # Fall back to generic behavior below
        pass

    # Generic auto-adjust column widths for other sheets
    for column in ws.columns:
        max_length = 0
        column_letter = column[0].column_letter

        for cell in column:
            try:
                val = '' if cell.value is None else str(cell.value)
                if len(val) > max_length:
                    max_length = len(val)
            except:
                pass

        adjusted_width = min(max_length + 2, config.EXCEL_MAX_COLUMN_WIDTH)
        ws.column_dimensions[column_letter].width = adjusted_width

    if title == config.SHEET_CATEGORY_SCORES:
        try:
            from openpyxl.utils import get_column_letter

            header_names = [cell.value for cell in ws[1]]
            header_to_index = {name: idx for idx, name in enumerate(header_names, start=1)}

            for name in _category_score_columns(header_names):
                col_idx = header_to_index.get(name)
                if col_idx is None:
                    continue
                for row in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx, max_row=ws.max_row):
                    for cell in row:
                        if isinstance(cell.value, (int, float)):
                            cell.number_format = _decimal_number_format()

            la_col_idx = header_to_index.get('la')
            if la_col_idx is not None:
                la_width = max(ws.column_dimensions[get_column_letter(la_col_idx)].width or 0, 8)
                for name in header_names:
                    if name == 'final' or (
                        _is_numbered_la_score_column(name)
                        and not str(name).endswith('_revised')
                    ):
                        ws.column_dimensions[get_column_letter(header_to_index[name])].width = la_width
        except Exception:
            pass

    if title == config.SHEET_LEARNING_ASSESSMENTS:
        try:
            header_names = [cell.value for cell in ws[1]]
            header_to_index = {name: idx for idx, name in enumerate(header_names, start=1)}

            for name in _learning_assessment_score_columns(header_names):
                col_idx = header_to_index.get(name)
                if col_idx is None:
                    continue
                for row in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx, max_row=ws.max_row):
                    for cell in row:
                        if isinstance(cell.value, (int, float)):
                            cell.number_format = _decimal_number_format()
        except Exception:
            pass

    # # Add borders
    # thin_border = Border(
    #     left=Side(style='thin'),
    #     right=Side(style='thin'),
    #     top=Side(style='thin'),
    #     bottom=Side(style='thin')
    # )

    # for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
    #     for cell in row:
    #         cell.border = thin_border

def main():
    """

    Main execution function.
    """

    print("=" * 80)
    print("GRADEBOOK GENERATOR")
    print("=" * 80)
    print()

    try:
        validation.validate_config()
    except ValueError as e:
        print(e)
        sys.exit(1)

    # Step 1: Load all data
    print("Step 1: Loading data...")
    print("-" * 40)

    roster_df = load_data.load_student_roster()
    attendance_df = load_data.load_attendance()
    pset_data = load_data.load_all_problem_sets()
    la_data = load_data.load_all_learning_assessments()

    # Manage missing scores before processing so manual oral-exam or alternate
    # problem-set entries can be injected into the in-memory source tables.
    missing_exams_df, missing_psets_df = load_data.manage_missing_scores(la_data, pset_data, roster_df)
    if config.DEBUG_LEVEL >= 2:
        debug_diagnostics.print_mapping_diagnostics(
            "la_data_after_missing_scores",
            la_data,
            score_columns=[config.GRADESCOPE_TOTAL_COL, config.GRADESCOPE_MAX_COL],
            id_column=config.GRADESCOPE_SID_COL,
        )
        debug_diagnostics.print_mapping_diagnostics(
            "pset_data_after_missing_scores",
            pset_data,
            score_columns=[config.GRADESCOPE_TOTAL_COL, config.GRADESCOPE_MAX_COL],
            id_column=config.GRADESCOPE_SID_COL,
        )
    rq_df = load_data.load_reading_quizzes()
    pset_subskills_df = load_data.load_problem_set_subskills()

    # Extra credit (optional)
    pset_ec_df, la_ec_df = load_data.load_extra_credit()

    print()

    # Step 2: Process grades
    print("Step 2: Processing grades...")
    print("-" * 40)

    pset_df = process_grades.process_all_psets(roster_df, pset_data)
    la_df = process_grades.process_all_las(roster_df, la_data)

    if config.DEBUG_LEVEL >= 2:
        debug_diagnostics.print_diagnostics(
            "processed_problem_sets",
            pset_df,
            id_column="SIS User ID",
        )
        debug_diagnostics.print_diagnostics(
            "processed_learning_assessments",
            la_df,
            id_column="SIS User ID",
        )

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

    print(f"Processed grades for {len(roster_df)} students")
    print()

    # Step 3: Create Excel workbook
    print("Step 3: Creating Excel workbook...")
    print("-" * 40)

    output_file = os.path.join(config.OUTPUT_PATH, config.OUTPUT_FILENAME)

    def _is_file_locked(path):
        """Return (locked: bool, reason: str).

        Detect Excel lock by checking for Excel temporary file (~$prefix) and by attempting
        to open the file for read/write. If the file does not exist, it's not considered locked.
        """
        dirpath, fname = os.path.split(path)
        tempname = "~$" + fname
        temp_path = os.path.join(dirpath, tempname)
        if os.path.exists(temp_path):
            return True, f"Detected Excel temporary lock file: {temp_path}"
        if not os.path.exists(path):
            return False, ""
        try:

            # Attempt to open the file read-write without truncating; this will fail on Windows
            # if another process (Excel) has an exclusive lock.
            fh = open(path, 'r+b')
            fh.close()
            return False, ""
        except PermissionError:
            return True, "Permission denied when attempting to open the file (likely open in Excel)"
        except Exception:

            # Conservatively treat unexpected errors as not locked; they'll surface later.
            return False, ""

    locked, lock_reason = _is_file_locked(output_file)
    if locked:
        print("Error: output file appears to be open or locked by another program.")
        if lock_reason:
            print(f"  Reason: {lock_reason}")
        print("Close the workbook in Excel and re-run this script. Exiting.")
        sys.exit(1)

    try:
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            # Summary sheet — round normalized [0,1] scores for workbook readability
            summary_df = create_summary_sheet(roster_df, round_scores(overall_df))
            summary_df.to_excel(writer, sheet_name=config.SHEET_SUMMARY, index=False)

            # Sorted summary (top-performing students first)
            sorted_summary_df = summary_df.sort_values(by='overall_revised', ascending=False)
            sorted_summary_df.to_excel(writer, sheet_name=config.SHEET_SUMMARY_SORTED, index=False)

            # Category Scores
            category_detail = roster_df[['Student', 'SIS User ID']].merge(
                category_scores_df, on='SIS User ID', how='left'
            )
            round_scores(
                category_detail,
                extra_score_cols=_category_score_columns(category_detail.columns),
            ).to_excel(writer, sheet_name=config.SHEET_CATEGORY_SCORES, index=False)

            # Problem Sets detail
            pset_detail_df = create_pset_detail_sheet(roster_df, pset_df)
            round_scores(pset_detail_df).to_excel(writer, sheet_name=config.SHEET_PROBLEM_SETS, index=False)

            # Learning Assessments detail
            la_detail_df = create_la_detail_sheet(roster_df, la_df)
            round_scores(
                la_detail_df,
                extra_score_cols=_learning_assessment_score_columns(la_detail_df.columns),
            ).to_excel(writer, sheet_name=config.SHEET_LEARNING_ASSESSMENTS, index=False)

            # Attendance (just reference)
            attendance_ref = roster_df[['Student', 'SIS User ID']].merge(
                attendance_df.drop(columns=['Student'], errors='ignore'), on='SIS User ID', how='left'
            )
            round_scores(attendance_ref).to_excel(writer, sheet_name=config.SHEET_ATTENDANCE, index=False)

            # Canvas roster (for reference)
            roster_df.to_excel(writer, sheet_name=config.SHEET_CANVAS_ROSTER, index=False)

            # Upload sheet for external grading system (Student ID, Grade)
            # Uses rounded-up letter grade when within the configured margin
            if 'letter_round' in summary_df.columns:
                upload_df = summary_df[['SIS User ID', 'letter_round']].copy()
                upload_df = upload_df.rename(columns={'SIS User ID': 'Student ID', 'letter_round': 'Grade'})
                upload_df.to_excel(writer, sheet_name=config.SHEET_UPLOAD, index=False)
            else:

                # Fallback to base letter grade if rounded column not present
                upload_df = summary_df[['SIS User ID', 'letter']].copy()
                upload_df = upload_df.rename(columns={'SIS User ID': 'Student ID', 'letter': 'Grade'})
                upload_df.to_excel(writer, sheet_name=config.SHEET_UPLOAD, index=False)
    except PermissionError:
        print("Error: Permission denied while writing the output file. It may be open in Excel.")
        print("Close the workbook and re-run this script.")
        sys.exit(1)
    except Exception as e:
        print(f"Error writing Excel file: {e}")
        sys.exit(1)

    # Step 4: Apply formatting
    print("Step 4: Applying formatting...")
    print("-" * 40)

    try:
        wb = openpyxl.load_workbook(output_file)
    except PermissionError:
        print("Error: Permission denied when loading the output workbook for formatting. Is it open in Excel?")
        sys.exit(1)
    except Exception as e:
        print(f"Error loading workbook for formatting: {e}")
        sys.exit(1)

    for sheet_name in wb.sheetnames:
        format_excel_sheet(wb[sheet_name], sheet_name)

    try:
        wb.save(output_file)
    except PermissionError:
        print("Error: Permission denied when saving the formatted workbook. It may be open in Excel.")
        sys.exit(1)
    except Exception as e:
        print(f"Error saving workbook: {e}")
        sys.exit(1)

    print()
    print("=" * 80)
    print("GRADEBOOK GENERATION COMPLETE")
    print("=" * 80)
    print(f"Output file: {output_file}")
    print()

    # Print summary statistics
    print("SUMMARY STATISTICS")
    print("-" * 40)
    print(f"Total students: {len(roster_df)}")
    print(f"Mean overall (revised): {overall_df['overall_revised'].mean() * 100:.2f}%")
    print(f"Median overall (revised): {overall_df['overall_revised'].median() * 100:.2f}%")
    print(f"Std dev overall (revised): {overall_df['overall_revised'].std() * 100:.2f}%")
    print()

    # Grade distribution (histogram)
    try:
        grade_counts_unrounded = overall_df['letter'].value_counts().to_dict()
        if 'letter_round' in overall_df.columns:
            grade_counts_rounded = overall_df['letter_round'].value_counts().to_dict()
        else:
            grade_counts_rounded = {}
        ordered_grades = [g for _, g in config.GRADE_CUTOFFS]
        if getattr(config, 'GRADE_FLOOR', None) and config.GRADE_FLOOR not in ordered_grades:
            ordered_grades.append(config.GRADE_FLOOR)
        from grade_processing import grade_histogram
        grade_histogram.print_grade_histogram(grade_counts_unrounded, grade_counts_rounded, ordered_grades=ordered_grades)
    except Exception as e:
        print(f"Could not render ASCII histogram: {e}")
    print()


    print("Done!")

if __name__ == "__main__":
    main()
