"""
Utility script to create or update the attendance Excel file.
"""

import sys
import os

import pandas as pd
import config
from grade_processing import load_data

NUM_WEEKS = 10  # Number of weekly columns to include in the template


def _confirm_overwrite_existing_attendance_file():
    if not os.path.exists(config.ATTENDANCE_FILE):
        return True

    print(f"Attendance file already exists at: {config.ATTENDANCE_FILE}")
    try:
        if not sys.stdin.isatty():
            print("Non-interactive session detected. Aborting to avoid overwriting existing file.")
            print("Run with 'update' to update scores or remove the existing file to recreate the template.")
            return False
    except Exception:
        print("Unable to confirm interactive session. Aborting to avoid overwriting existing file.")
        return False

    resp = input("Overwrite existing attendance file? Type 'yes' to overwrite: ").strip().lower()
    if resp not in ("y", "yes"):
        print("Aborting. Attendance file not overwritten.")
        return False
    return True


def write_gradescope_attendance_workbook(confirm_overwrite=False):
    """
    Create/update the attendance workbook from activity-sheet submission times
    in the main Gradescope export.
    """
    if confirm_overwrite and not _confirm_overwrite_existing_attendance_file():
        return

    attendance_df = load_data.build_gradescope_activity_attendance()
    attendance_df.to_excel(config.ATTENDANCE_FILE, index=False, sheet_name=config.SHEET_ATTENDANCE)

    print(f"Automatic attendance workbook written to: {config.ATTENDANCE_FILE}")
    if len(attendance_df) > 0:
        print(f"Mean attendance: {attendance_df['attendance'].mean() * 100:.1f}%")


def create_attendance_template():
    """
    Create a blank attendance file with a two-line header:
    - First header row: Week labels (Week 1 .. Week 10)
    - Second header row: number of days tracked that week (initialized to 0)
    Student rows should contain per-week fractions (0..1) or counts; totals are computed on update.

    If the attendance file already exists, ask the user to confirm overwriting to avoid accidental recreation.
    """

    if getattr(config, 'ATTENDANCE_AUTO_FROM_GRADESCOPE', False):
        write_gradescope_attendance_workbook(confirm_overwrite=True)
        return

    # If the attendance file already exists, prompt for confirmation to avoid accidental overwrite
    if not _confirm_overwrite_existing_attendance_file():
        return

    roster_df = load_data.load_student_roster()

    # Build MultiIndex columns: (top, second)
    top = ['Student', 'SIS User ID', 'SIS Login ID']
    second = ['', '', '']

    for i in range(1, NUM_WEEKS + 1):
        top.append(f'Week {i}')
        second.append(0)  # reserved for 'days tracked' for that week

    # Totals and final score columns
    top.extend(['Total Present', 'Total Tracked', 'attendance'])
    second.extend(['', '', ''])

    columns = pd.MultiIndex.from_arrays([top, second])

    # Prepare rows
    rows = []
    for _, r in roster_df.iterrows():
        row = [
            r.get('Student', ''),
            r.get('SIS User ID', ''),
            r.get('SIS Login ID', ''),
        ]
        row.extend([0.0] * NUM_WEEKS)  # per-week student fractions/counts
        row.extend([0.0, 0.0, 0.0])  # Total Present, Total Tracked, attendance
        rows.append(row)

    attendance_df = pd.DataFrame(rows, columns=columns)

    # Save with explicit two-line header and without writing the DataFrame index.
    _save_df_two_level_header(attendance_df, config.ATTENDANCE_FILE, config.SHEET_ATTENDANCE)

    print(f"Attendance template created at: {config.ATTENDANCE_FILE}")
    print("Edit the second header row (under each 'Week X') to set the number of days tracked that week.")
    print("Fill each student's Week columns with a fraction (days present / days tracked) or a count (days present).")
    print("Then run: python update_attendance.py update")


def _parse_tracked_number(val):

    # Attempt to coerce header value to an integer number of days.
    try:
        if pd.isna(val):
            return 0
    except:
        pass
    try:
        return int(val)
    except Exception:
        try:
            return int(float(val))
        except Exception:
            return 0


def _drop_excel_index_columns(df):
    """
    Remove extraneous index columns created when Excel files were written with index=True.
    Returns a DataFrame with such columns removed.
    """
    if isinstance(df.columns, pd.MultiIndex):
        def _unnamed(x):
            return pd.isna(x) or (isinstance(x, str) and (x.strip() == '' or x.startswith('Unnamed')))
        drop_cols = [c for c in df.columns if _unnamed(c[0]) and _unnamed(c[1])]
        if drop_cols:
            df = df.drop(columns=drop_cols)
    else:
        unnamed = [col for col in df.columns if str(col).startswith('Unnamed')]
        if unnamed:
            df = df.drop(columns=unnamed)
    return df


def _save_df_two_level_header(df, path, sheet_name):
    """
    Save DataFrame with a two-row header (top, second) without writing the DataFrame index.
    Works when df.columns is a MultiIndex of length 2. For single-level columns, second header row will be blank.
    """
    with pd.ExcelWriter(path, engine='openpyxl') as writer:

        # Create a body copy with simple column labels so pandas won't attempt to format a MultiIndex header
        df_body = df.copy()
        df_body.columns = list(range(len(df_body.columns)))

        # Write data starting at row 3 (startrow=2), without header and without index.
        df_body.to_excel(writer, index=False, header=False, startrow=2, sheet_name=sheet_name)
        ws = writer.sheets[sheet_name]

        # Write the two header rows from the original MultiIndex
        for col_idx, col in enumerate(df.columns, start=1):
            if isinstance(col, tuple):
                top = col[0]
                second = col[1]
            else:
                top = col
                second = ''
            ws.cell(row=1, column=col_idx, value=top)
            ws.cell(row=2, column=col_idx, value=second)


def update_attendance_scores():
    """
    Recalculate attendance scores from a two-line header format.
    """

    if getattr(config, 'ATTENDANCE_AUTO_FROM_GRADESCOPE', False):
        write_gradescope_attendance_workbook(confirm_overwrite=False)
        return

    if not os.path.exists(config.ATTENDANCE_FILE):
        print("Attendance file not found. Creating template...")
        create_attendance_template()
        return

    # Prefer reading the two-line header format
    df = None

    # Try the standard MultiIndex read first
    try:
        df = pd.read_excel(config.ATTENDANCE_FILE, header=[0, 1], sheet_name=config.SHEET_ATTENDANCE)

        # Drop any extraneous index columns written by older script runs
        df = _drop_excel_index_columns(df)
    except Exception:
        df = None

    # If standard read didn't produce a usable MultiIndex, try constructing it from the first two rows
    if df is None or not isinstance(df.columns, pd.MultiIndex):
        try:
            df0 = pd.read_excel(config.ATTENDANCE_FILE, header=0, sheet_name=config.SHEET_ATTENDANCE)

            # If leftmost unnamed index column exists, drop it
            if 'Unnamed: 0' in df0.columns:
                df0 = df0.drop(columns=['Unnamed: 0'])

            # Compatibility path for attendance files produced by older pandas
            # writes, where the intended second header row may have been saved
            # as ordinary data.
            # Build MultiIndex from the first two rows
            top = [x if not pd.isna(x) else '' for x in df0.iloc[0].tolist()]
            second = [x if not pd.isna(x) else '' for x in df0.iloc[1].tolist()]
            columns = pd.MultiIndex.from_arrays([top, second])
            df = df0.iloc[2:].copy()
            df.columns = columns
        except Exception:
            df = None

    if isinstance(df, pd.DataFrame) and isinstance(df.columns, pd.MultiIndex):

        # Identify week columns (top-level starts with 'Week')
        week_cols = [c for c in df.columns if str(c[0]).startswith('Week')]
        if week_cols:

            # Extract tracked days for each week from the second-level header
            tracked_per_week = [_parse_tracked_number(c[1]) for c in week_cols]
            total_tracked = sum(tracked_per_week)

            # Drop artifact rows that are entirely empty across student and week columns
            student_cols = [c for c in df.columns if c[0] in ('Student', 'SIS User ID', 'SIS Login ID')]
            data_cols = student_cols + week_cols
            mask = df[data_cols].notna().any(axis=1)
            df = df.loc[mask].copy()
            df.reset_index(drop=True, inplace=True)

            # Compute total days present per student
            total_present = pd.Series(0.0, index=df.index, dtype=float)
            for col, n in zip(week_cols, tracked_per_week):
                series = pd.to_numeric(df[col], errors='coerce').fillna(0)

                # If column entries look like counts (>1), treat them as counts; otherwise as fractions
                if series.max() > 1.0001:
                    days = series  # already counts
                else:
                    days = series * n
                total_present += days

            # Compute attendance score as ratio of days present / total tracked
            if total_tracked > 0:
                attendance_scores = (total_present / total_tracked).clip(0, 1)
            else:
                attendance_scores = pd.Series(0.0, index=df.index)

            # Assign totals into DataFrame (as MultiIndex columns)
            df[('Total Present', '')] = total_present
            df[('Total Tracked', '')] = total_tracked
            df[('attendance', '')] = attendance_scores

            # Reorder columns: student info, weeks, totals
            student_cols = [c for c in df.columns if c[0] in ('Student', 'SIS User ID', 'SIS Login ID')]
            totals_cols = [('Total Present', ''), ('Total Tracked', ''), ('attendance', '')]

            # Maintain only existing columns
            ordered = student_cols + week_cols + [c for c in totals_cols if c in df.columns]
            df = df.reindex(columns=ordered)

            # Save back using helper that writes a clean two-line header without index
            _save_df_two_level_header(df, config.ATTENDANCE_FILE, config.SHEET_ATTENDANCE)

            print(f"Attendance scores updated in: {config.ATTENDANCE_FILE}")
            if len(attendance_scores) > 0:
                print(f"Mean attendance: {attendance_scores.mean() * 100:.1f}%")
            return

    print("Unrecognized attendance file format. Please ensure the sheet has a two-line header")
    print("with 'Week 1'..'Week 10' in the first row and tracked-days in the second row.")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'update':
        update_attendance_scores()
    else:
        create_attendance_template()
