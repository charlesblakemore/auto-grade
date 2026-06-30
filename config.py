"""
Central configuration file for grade calculations.
Edit the values in this file to adjust grading parameters.
"""

import os

# ============================================================================
# FILE PATHS
# ============================================================================
# String prepended to all generated output files
COURSE_PREFIX = 'course_year_quarter'  # e.g. 'ph101_20XX_q1'

# Change these if you use different subfolder naming
BASE_PATH = os.path.dirname(os.path.abspath(__file__))
GRADESCOPE_PATH = os.path.join(BASE_PATH, "gradescope")
CANVAS_PATH = os.path.join(BASE_PATH, "canvas")
OUTPUT_PATH = BASE_PATH

# ============================================================================
# GRADE WEIGHTS
# ============================================================================
WEIGHTS = {
    'problem_sets': 0.20,
    'la_1': 0.20,          # Midterm 1
    'la_2': 0.20,          # Midterm 2
    'final': 0.30,         # Final exam
    'attendance': 0.10,
    'reading_quizzes': 0.0,
}

# Note: WEIGHTS are normalized by their sum in the grade calculation.
# Values do not need to sum to 1.0 — set a category weight to 0 to exclude it.
# This will increase the relative fraction of the other categories if they
# don't sum to 1.0, but can be useful in calculating mid-quarter grades
#
# If N_LEARNING_ASSESSMENTS is increased below, add one weight entry per
# numbered midterm (for example, 'la_3' when N_LEARNING_ASSESSMENTS = 3).
#
# If problem-set sub-skills are enabled below, PSET_SUBSKILLS_WEIGHT_FRACTION
# splits the configured 'problem_sets' weight between Gradescope problem sets
# and Canvas problem-set sub-skills. For example, problem_sets=0.30 and
# fraction=0.05 yields effective weights 0.285 and 0.015.

# ============================================================================
# ATTENDANCE
# ============================================================================
ATTENDANCE_FILE = os.path.join(BASE_PATH, f"{COURSE_PREFIX}_attendance.xlsx")

# If False, attendance is tracked through the manual workbook created by
# update_attendance.py. If True, attendance is calculated from activity-sheet
# submissions in the main Gradescope export.
ATTENDANCE_AUTO_FROM_GRADESCOPE = False

# Settings used only when ATTENDANCE_AUTO_FROM_GRADESCOPE=True.
ATTENDANCE_ACTIVITY_SHEET_COUNT = 30   # This is a search upper-limit. 
ATTENDANCE_ACTIVITY_SHEET_PATTERN = "Activity Sheet {i}"
ATTENDANCE_ACTIVITY_SUBMISSION_TIME_SUFFIX = " - Submission Time"
ATTENDANCE_ALLOWED_NON_GROUP_OR_BLANK = 3   # Effectively: number of unexcused absences

# The update_attendance.py script produces an 'attendance' column normalized to [0, 1]

# ============================================================================
# PROBLEM SETS
# ============================================================================
N_PROBLEM_SETS = 9  # Total number of problem sets (excluding PS0, which is usually not counted)
PSET_POINTS_BACK_FRACTION = 0.5  # Fraction of lost points recoverable through revisions
PSET_NO_REVISION_THRESHOLD = 3  # Problems worth <= this many points are not eligible for revision
PSET_DROP_LOWEST = True  # If True, drop each student's lowest-scoring problem set

# Problem Set Sub-skills are Canvas assignments, usually Canvas quizzes, that
# count as a small fraction of the problem-set category.
PSET_SUBSKILLS_ENABLED = False
N_PSET_SUBSKILLS = N_PROBLEM_SETS
PSET_SUBSKILLS_ASSIGNMENT_PATTERN = "Problem Set {i}: Sub-skills"
PSET_SUBSKILLS_WEIGHT_FRACTION = 0.05   # Fraction of problem sets category

# ============================================================================
# LEARNING ASSESSMENTS
# ============================================================================
N_LEARNING_ASSESSMENTS = 2  # Not including final

# Points back fraction for each LA (can be different for each)
LA_POINTS_BACK_FRACTIONS = {
    1: 0.25,
    2: 0.25,
    # Final doesn't have revisions, so no entry needed. If more LAs are added,
    # include another term here, e.g., 3: 0.25
}
LA_POINTS_BACK_DEFAULT = 0.25  # Fallback fraction if LA number not in LA_POINTS_BACK_FRACTIONS

# ============================================================================
# REFLECTION RUBRIC
# ============================================================================
REFLECTION_MAX_SCORE = 5.0  # Maximum score on the reflection/revision rubric

# ============================================================================
# READING QUIZZES
# ============================================================================
# Reading quizzes are tracked via Canvas (not Gradescope).
# Set RQ_ENABLED = False if this course does not use reading quizzes.
RQ_ENABLED = False
N_READING_QUIZZES = 30  # Expected number of reading quizzes, but only an upper limit.
RQ_ASSIGNMENT_PATTERN = "RQ {i}"  # Canvas column name pattern (e.g., "RQ 1", "RQ 2")

# ============================================================================
# Z-SCORE CALCULATION
# ============================================================================
Z_SCORE_THRESHOLD = 0.50  # Exclude scores below this fraction when calculating mean/std

# ============================================================================
# PRO-RATE THRESHOLDS
# ============================================================================
# Per-category pro-rate threshold (value in [0, 1], or None to disable).
# If a student's score >= threshold, they receive 1.0 for that category.
# Otherwise their score is divided by the threshold (effectively prorated).
# Example: threshold=0.9 means scoring 0.85 → 0.85/0.9 ≈ 0.944
# Applies only to problem_sets, problem_set_subskills, attendance, and
# reading_quizzes. Not LAs.
PRORATE_THRESHOLDS = {
    'problem_sets': None,
    'problem_set_subskills': None,
    'attendance': None,
    'reading_quizzes': None,
}

# ============================================================================
# LETTER GRADE CUTOFFS
# ============================================================================
# List of (minimum_score, letter) pairs, evaluated in descending score order.
# The default has 10% for each letter grade, the upper/lower 3% for +/- and 4%
# for the 'middle letter' of the category. The list need not include every 
# letter grade/modifier combo, e.g. if you don't want to use A+ or D-, they
# can simply be omitted.
#
# Adjust as needed!
GRADE_CUTOFFS = [
    (0.97, 'A+'),
    (0.93, 'A'),
    (0.90, 'A-'),
    (0.87, 'B+'),
    (0.83, 'B'),
    (0.80, 'B-'),
    (0.77, 'C+'),
    (0.73, 'C'),
    (0.70, 'C-'),
    (0.67, 'D+'),
    (0.63, 'D'),
    (0.60, 'D-'),
]
GRADE_FLOOR = 'F'  # Grade assigned when score is below all cutoffs

# For S/NC (i.e. pass/fail) grading
# GRADE_CUTOFFS = [
#     (0.70, 'S'),
# ]
# GRADE_FLOOR = 'NC'

# Rounding margin for letter-grade cutoffs (fractional points, e.g., 0.01 = 1%)
GRADE_ROUNDING_MARGIN = 0.01

# ============================================================================
# EXTRA CREDIT FILES
# ============================================================================
# These are CSV files from the Gradescope "Export Evaluations" function, which
# has problem specific application of rubric items. Sometimes, a minor amount
# of extra credit is awarded for a sub-part of a problem, and this is how it's
# been tracked
PSET_EXTRA_CREDIT_CSV = None  # e.g. os.path.join(BASE_PATH, "extra_credit", "problem_set_extra_credit.csv")
LA_EXTRA_CREDIT_CSV = None    # e.g. os.path.join(BASE_PATH, "extra_credit", "learning_assessment_extra_credit.csv")

# ============================================================================
# GRADESCOPE FILE NAMING
# ============================================================================
# The main grades export file
GRADESCOPE_MAIN_FILE = 'Course_Term_YYYY_grades.csv'  # e.g. "Physics_101_Fall_20XX_grades.csv"

# Naming patterns for individual assignments. Expect consistent naming across
# all assignments of a given type. The {i} is replaced with the assignment number.
PSET_PATTERN = "Problem_Set_{i}_scores.csv"
PSET_REFLECTION_PATTERN = "Problem_Set_{i}_-_Reflections_and_Revisions_scores.csv"

LA_PATTERN = "Learning_Assessment_{i}_scores.csv"
LA_REFLECTION_PATTERN = "Learning_Assessment_{i}_-_Reflections_and_Revisions_scores.csv"

FINAL_PATTERN = "Final_Learning_Assessment_scores.csv"

# Gradescope CSV column names (update if Gradescope changes its export format)
GRADESCOPE_SID_COL = 'SID'
GRADESCOPE_TOTAL_COL = 'Total Score'
GRADESCOPE_MAX_COL = 'Max Points'

# ============================================================================
# CANVAS EXPORT COLUMNS
# ============================================================================
# These shouldn't change unless Canvas changes its export format.
CANVAS_ID_COLUMNS = ['Student', 'ID', 'SIS User ID', 'SIS Login ID', 'Section', 'SU ID']
CANVAS_TEST_STUDENT_NAME = 'Student, Test'  # Row to exclude from the roster

# ============================================================================
# OUTPUT SETTINGS
# ============================================================================
OUTPUT_FILENAME = f"{COURSE_PREFIX}_gradebook.xlsx"

# Maximum number of decimal places displayed for normalized scores in the main
# gradebook workbook. Trailing zeros are hidden, and stored numeric values are
# rounded to one extra place.
OUTPUT_SCORE_DECIMAL_PLACES = 4

# Debug verbosity level:
# 0 = no debug output (default)
# 1 = light debug: file loads, missing files, warnings
# 2 = full debug: detailed introspection
DEBUG_LEVEL = 0

# Excel workbook sheet names
SHEET_SUMMARY = 'Summary'
SHEET_SUMMARY_SORTED = 'Summary (Sorted)'
SHEET_PROBLEM_SETS = 'Problem Sets'
SHEET_LEARNING_ASSESSMENTS = 'Learning Assessments'
SHEET_ATTENDANCE = 'Attendance'
SHEET_CATEGORY_SCORES = 'Category Scores'
SHEET_CANVAS_ROSTER = 'Canvas Roster'
SHEET_UPLOAD = 'Upload'

# Excel formatting
EXCEL_HEADER_COLOR = '366092'  # Header fill color (hex, no leading #)
EXCEL_MAX_COLUMN_WIDTH = 50

# Missing scores tracking
MISSING_SCORES_FILE = os.path.join(BASE_PATH, f"{COURSE_PREFIX}_missing_scores.xlsx")
MISSING_EXAMS_SHEET = 'Missing Exams'
MISSING_PSETS_SHEET = 'Missing Problem Sets'
