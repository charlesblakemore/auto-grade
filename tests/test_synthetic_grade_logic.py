#!/usr/bin/env python3
"""Synthetic tests for core gradebook logic.

These tests use in-memory DataFrames and temporary directories only. They do
not read or create real Canvas, Gradescope, extra-credit, or gradebook files in
the project tree.
"""

import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl
import pandas as pd

import config
import generate_gradebook
import verify_gradescope_files
from grade_processing import debug_diagnostics, load_data, process_grades, sid_utils, validation
from tools.inspect_student_grade import _first_available_value


class ConfigPatch:
    def __init__(self, **updates):
        self.updates = updates
        self.original = {}

    def __enter__(self):
        for name, value in self.updates.items():
            self.original[name] = getattr(config, name)
            setattr(config, name, value)

    def __exit__(
            self, exc_type, exc, tb
        ):
        for name, value in self.original.items():
            setattr(config, name, value)


def gradescope_df(sids, totals, max_points):
    return pd.DataFrame({
        config.GRADESCOPE_SID_COL: sids,
        config.GRADESCOPE_TOTAL_COL: totals,
        config.GRADESCOPE_MAX_COL: max_points,
    })


class SyntheticGradeLogicTests(unittest.TestCase):
    def test_sid_matching_handles_leading_zero_changes(self):
        df = pd.DataFrame({"SID": ["00123", "00456"]})

        mask = sid_utils.sid_match_mask(df, "123", "SID")

        self.assertEqual(df.loc[mask, "SID"].tolist(), ["00123"])
        self.assertEqual(sid_utils.normalize_sid("00123.0"), "00123")
        self.assertEqual(sid_utils.sid_numeric_key("00123"), "123")

    def test_pset_revision_respects_no_revision_threshold(self):
        pset_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001"],
            config.GRADESCOPE_TOTAL_COL: [5.0],
            config.GRADESCOPE_MAX_COL: [10.0],
            "Problem 1 (2 pts)": [1.0],
            "Problem 2 (8 pts)": [4.0],
        })
        reflection_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["1"],
            "Problem 1 (2 pts)": [5.0],
            "Problem 2 (8 pts)": [5.0],
        })

        result = process_grades.calculate_pset_revised_score(
            "001",
            pset_df,
            reflection_df,
            [("1", 2.0), ("2", 8.0)],
        )

        self.assertEqual(result["original"], 5.0)
        self.assertEqual(result["max"], 10.0)
        self.assertAlmostEqual(result["revised"], 7.0)

    def test_process_all_las_applies_revisions_for_three_learning_assessments(self):
        roster = pd.DataFrame({"SIS User ID": ["001"]})
        la_data = {}
        for la_number, original_score in [(1, 5.0), (2, 6.0), (3, 7.0)]:
            la_data[f"la_{la_number}"] = pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001"],
                config.GRADESCOPE_TOTAL_COL: [original_score],
                config.GRADESCOPE_MAX_COL: [10.0],
                "Problem 1 (10 pts)": [original_score],
            })
            la_data[f"la_{la_number}_reflection"] = pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001"],
                "Problem 1 (10 pts)": [5.0],
            })
            la_data[f"la_{la_number}_problems"] = [("1", 10.0)]

        with ConfigPatch(
            N_LEARNING_ASSESSMENTS=3,
            LA_POINTS_BACK_FRACTIONS={1: 0.10, 2: 0.20, 3: 0.30},
        ):
            result = process_grades.process_all_las(roster, la_data)

        self.assertAlmostEqual(result.loc[0, "la1_revised"], 5.5)
        self.assertAlmostEqual(result.loc[0, "la2_revised"], 6.8)
        self.assertAlmostEqual(result.loc[0, "la3_revised"], 7.9)

    def test_la1_revision_uses_question_labeled_gradescope_columns(self):
        roster = pd.DataFrame({"SIS User ID": ["001"]})
        la_data = {}

        for la_number, original_score, problem_label in [
            (1, 5.0, "Question 1"),
            (2, 6.0, "Problem 1"),
            (3, 7.0, "Problem 1"),
        ]:
            la_data[f"la_{la_number}"] = pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001"],
                config.GRADESCOPE_TOTAL_COL: [original_score],
                config.GRADESCOPE_MAX_COL: [10.0],
                f"{problem_label} (10 pts)": [original_score],
            })
            la_data[f"la_{la_number}_reflection"] = pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001"],
                f"{problem_label} (10 pts)": [5.0],
            })
            la_data[f"la_{la_number}_problems"] = load_data.parse_problems_from_gradescope(
                la_data[f"la_{la_number}"]
            )

        with ConfigPatch(
            N_LEARNING_ASSESSMENTS=3,
            LA_POINTS_BACK_FRACTIONS={1: 0.50, 2: 0.50, 3: 0.50},
        ):
            result = process_grades.process_all_las(roster, la_data)

        self.assertAlmostEqual(result.loc[0, "la1_revised"], 7.5)
        self.assertAlmostEqual(result.loc[0, "la2_revised"], 8.0)
        self.assertAlmostEqual(result.loc[0, "la3_revised"], 8.5)

    def test_la_revision_prefers_gradescope_problem_prefix_over_title(self):
        roster = pd.DataFrame({"SIS User ID": ["001"]})
        la_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001"],
            config.GRADESCOPE_TOTAL_COL: [15.0],
            config.GRADESCOPE_MAX_COL: [50.0],
            "1: Physical Explanation and Sensemaking (15.0 pts)": [5.0],
            "2: Revisiting the Crane (15.0 pts)": [5.0],
            "3: Tipping a Cow (20.0 pts)": [5.0],
        })
        reflection_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001"],
            "1: Problem 1 (5.0 pts)": [5.0],
            "2: Problem 1 (5.0 pts)": [5.0],
            "3: Problem 1 (5.0 pts)": [5.0],
        })
        la_data = {
            "la_1": la_df,
            "la_1_reflection": reflection_df,
            "la_1_problems": load_data.parse_problems_from_gradescope(la_df),
        }

        with ConfigPatch(N_LEARNING_ASSESSMENTS=1, LA_POINTS_BACK_FRACTIONS={1: 0.50}):
            result = process_grades.process_all_las(roster, la_data)

        self.assertEqual(la_data["la_1_problems"], [("1", 15.0), ("2", 15.0), ("3", 20.0)])
        self.assertAlmostEqual(result.loc[0, "la1"], 15.0)
        self.assertAlmostEqual(result.loc[0, "la1_revised"], 32.5)

    def test_la_revision_prefers_populated_duplicate_reflection_row(self):
        la_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001"],
            config.GRADESCOPE_TOTAL_COL: [5.0],
            config.GRADESCOPE_MAX_COL: [10.0],
            "Problem 1 (10 pts)": [5.0],
        })
        reflection_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001", "001"],
            "Problem 1 (10 pts)": [0.0, 5.0],
        })

        with ConfigPatch(LA_POINTS_BACK_FRACTIONS={1: 0.50}):
            result = process_grades.calculate_la_revised_score(
                "001",
                la_df,
                reflection_df,
                [("1", 10.0)],
                1,
            )

        self.assertAlmostEqual(result["revised"], 7.5)

    def test_la_revision_matches_exact_problem_number(self):
        la_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001"],
            config.GRADESCOPE_TOTAL_COL: [4.0],
            config.GRADESCOPE_MAX_COL: [10.0],
            "Problem 10 (10 pts)": [0.0],
            "Problem 1 (10 pts)": [4.0],
        })
        reflection_df = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["001"],
            "Problem 10 (10 pts)": [0.0],
            "Problem 1 (10 pts)": [5.0],
        })

        with ConfigPatch(LA_POINTS_BACK_FRACTIONS={1: 0.50}):
            result = process_grades.calculate_la_revised_score(
                "001",
                la_df,
                reflection_df,
                [("1", 10.0)],
                1,
            )

        self.assertAlmostEqual(result["revised"], 7.0)

    def test_category_scores_drop_lowest_revised_pset(self):
        pset_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "ps1": [5.0],
            "ps1_revised": [5.0],
            "ps1_max": [10.0],
            "ps2": [9.0],
            "ps2_revised": [9.0],
            "ps2_max": [10.0],
        })
        la_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "la1": [8.0],
            "la1_revised": [8.0],
            "la1_max": [10.0],
            "la2": [7.0],
            "la2_revised": [7.0],
            "la2_max": [10.0],
            "final": [9.0],
            "final_max": [10.0],
        })
        attendance_df = pd.DataFrame({"SIS User ID": ["001"], "attendance": [1.0]})

        with ConfigPatch(N_PROBLEM_SETS=2, PSET_DROP_LOWEST=True):
            result = process_grades.calculate_category_scores(pset_df, la_df, attendance_df, None)

        self.assertAlmostEqual(result.loc[0, "pset_total_revised"], 9.0)
        self.assertAlmostEqual(result.loc[0, "pset_total_max"], 10.0)
        self.assertAlmostEqual(result.loc[0, "pset_revised"], 0.9)
        self.assertNotIn("final_revised", result.columns)

    def test_extra_credit_sid_matching_handles_leading_zero_changes(self):
        pset_df = pd.DataFrame({
            "SIS User ID": ["00123"],
            "ps1": [8.0],
            "ps1_revised": [8.0],
            "ps1_max": [10.0],
        })
        la_df = pd.DataFrame({"SIS User ID": ["00123"]})
        attendance_df = pd.DataFrame({"SIS User ID": ["00123"], "attendance": [0.0]})
        pset_ec_df = pd.DataFrame({
            "SIS User ID": ["123"],
            "Full Solution (+3 pts)": ["TRUE"],
        })

        with ConfigPatch(PSET_DROP_LOWEST=False):
            result = process_grades.calculate_category_scores(
                pset_df,
                la_df,
                attendance_df,
                None,
                pset_ec_df=pset_ec_df,
            )

        self.assertAlmostEqual(result.loc[0, "pset_total_revised"], 10.0)
        self.assertAlmostEqual(result.loc[0, "pset_revised"], 1.0)

    def test_la_extra_credit_splits_across_all_loaded_learning_assessments(self):
        pset_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "ps1": [0.0],
            "ps1_revised": [0.0],
            "ps1_max": [0.0],
        })
        la_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "la1": [8.0],
            "la1_revised": [8.0],
            "la1_max": [10.0],
            "la2": [7.0],
            "la2_revised": [7.0],
            "la2_max": [10.0],
            "la3": [5.0],
            "la3_revised": [5.0],
            "la3_max": [10.0],
        })
        attendance_df = pd.DataFrame({"SIS User ID": ["001"], "attendance": [0.0]})
        la_ec_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "Common rubric item (+6 pts)": ["TRUE"],
        })
        weights = {
            "problem_sets": 0.0,
            "la_1": 1.0,
            "la_2": 1.0,
            "la_3": 1.0,
            "final": 0.0,
            "attendance": 0.0,
            "reading_quizzes": 0.0,
        }

        with ConfigPatch(N_LEARNING_ASSESSMENTS=3, PSET_DROP_LOWEST=False, WEIGHTS=weights):
            result = process_grades.calculate_category_scores(
                pset_df,
                la_df,
                attendance_df,
                None,
                la_ec_df=la_ec_df,
            )
            overall = process_grades.calculate_overall_grade(result)

        self.assertAlmostEqual(result.loc[0, "la1_revised"], 1.0)
        self.assertAlmostEqual(result.loc[0, "la2_revised"], 0.9)
        self.assertAlmostEqual(result.loc[0, "la3_revised"], 0.7)
        self.assertNotIn("la", result.columns)
        self.assertNotIn("la_revised", result.columns)
        self.assertAlmostEqual(overall.loc[0, "la_revised"], (1.0 + 0.9 + 0.7) / 3)

    def test_overall_grade_includes_third_learning_assessment_weight(self):
        category_scores = pd.DataFrame({
            "SIS User ID": ["001"],
            "pset": [0.0],
            "pset_revised": [0.0],
            "pset_subskills": [0.0],
            "la1": [0.0],
            "la1_revised": [0.0],
            "la2": [0.0],
            "la2_revised": [0.0],
            "la3": [1.0],
            "la3_revised": [1.0],
            "final": [0.0],
            "attendance": [0.0],
            "rq": [0.0],
        })
        weights = {
            "problem_sets": 0.0,
            "la_1": 0.0,
            "la_2": 0.0,
            "la_3": 1.0,
            "final": 0.0,
            "attendance": 0.0,
            "reading_quizzes": 0.0,
        }

        with ConfigPatch(N_LEARNING_ASSESSMENTS=3, WEIGHTS=weights):
            result = process_grades.calculate_overall_grade(category_scores)

        self.assertAlmostEqual(result.loc[0, "overall_revised"], 1.0)
        self.assertAlmostEqual(result.loc[0, "la"], 1.0)
        self.assertAlmostEqual(result.loc[0, "la_revised"], 1.0)

    def test_manage_missing_scores_applies_manual_fraction_from_temp_workbook(self):
        roster = pd.DataFrame({
            "Student": ["Ada"],
            "SIS User ID": ["001"],
            "SIS Login ID": ["ada"],
        })
        la_data = {
            "la_1": gradescope_df(["1"], [0.0], [10.0]),
            "la_2": gradescope_df(["001"], [9.0], [10.0]),
            "final": gradescope_df(["001"], [8.0], [10.0]),
        }
        pset_data = {}

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0):
                exams, psets = load_data.manage_missing_scores(la_data, pset_data, roster)
                exams.loc[0, "LA1"] = 0.8
                with pd.ExcelWriter(missing_file, engine="openpyxl") as writer:
                    exams.to_excel(writer, sheet_name=config.MISSING_EXAMS_SHEET, index=False)
                    psets.to_excel(writer, sheet_name=config.MISSING_PSETS_SHEET, index=False)

                load_data.manage_missing_scores(la_data, pset_data, roster)

        self.assertAlmostEqual(float(la_data["la_1"].loc[0, config.GRADESCOPE_TOTAL_COL]), 8.0)

    def test_manual_missing_la_score_populates_revised_score(self):
        roster = pd.DataFrame({
            "Student": ["Ada"],
            "SIS User ID": ["001"],
            "SIS Login ID": ["ada"],
        })
        la_data = {
            "la_1": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001"],
                config.GRADESCOPE_TOTAL_COL: [0.0],
                config.GRADESCOPE_MAX_COL: [10.0],
                "Problem 1 (10 pts)": [0.0],
            }),
            "la_1_reflection": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001"],
                "Problem 1 (10 pts)": [0.0],
            }),
            "la_1_problems": [("1", 10.0)],
            "la_2": gradescope_df(["001"], [9.0], [10.0]),
            "final": gradescope_df(["001"], [8.0], [10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                exams, psets = load_data.manage_missing_scores(la_data, {}, roster)
                exams.loc[0, "LA1"] = 0.8
                with pd.ExcelWriter(missing_file, engine="openpyxl") as writer:
                    exams.to_excel(writer, sheet_name=config.MISSING_EXAMS_SHEET, index=False)
                    psets.to_excel(writer, sheet_name=config.MISSING_PSETS_SHEET, index=False)

                load_data.manage_missing_scores(la_data, {}, roster)
                processed = process_grades.process_all_las(roster, la_data)

        self.assertAlmostEqual(processed.loc[0, "la1"], 8.0)
        self.assertAlmostEqual(processed.loc[0, "la1_revised"], 8.0)

    def test_manage_missing_scores_autosizes_workbook_columns(self):
        roster = pd.DataFrame({
            "Student": ["Alexandria Very Long Synthetic Student Name"],
            "SIS User ID": ["001"],
            "SIS Login ID": ["ada"],
        })
        la_data = {
            "la_1": gradescope_df(["001"], [0.0], [10.0]),
            "la_2": gradescope_df(["001"], [9.0], [10.0]),
            "final": gradescope_df(["001"], [8.0], [10.0]),
        }
        pset_data = {}

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, EXCEL_MAX_COLUMN_WIDTH=18):
                load_data.manage_missing_scores(la_data, pset_data, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]

                self.assertEqual(worksheet.column_dimensions["B"].width, 18)

    def test_manage_missing_scores_writes_exam_replacement_suggestions(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": gradescope_df(["001", "002", "003"], [0.0, 8.0, 10.0], [10.0, 10.0, 10.0]),
            "la_2": gradescope_df(["001", "002", "003"], [9.0, 6.0, 10.0], [10.0, 10.0, 10.0]),
            "final": gradescope_df(["001", "002", "003"], [8.0, 7.0, 10.0], [10.0, 10.0, 10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                header_map = {value: index + 1 for index, value in enumerate(headers)}

                self.assertEqual(headers[:7], [
                    "SIS User ID",
                    "Student",
                    "LA1",
                    "LA1 Replacement",
                    "LA2",
                    "LA2 Replacement",
                    "Final",
                ])
                self.assertEqual(worksheet.cell(row=2, column=1).value, "class_mean")
                self.assertEqual(worksheet.cell(row=3, column=1).value, "class_std")
                self.assertAlmostEqual(worksheet.cell(row=2, column=header_map["LA1"]).value, 0.9)
                self.assertEqual(
                    worksheet.cell(row=2, column=header_map["LA1"]).number_format,
                    "0.####",
                )

                ada_row = next(
                    row for row in worksheet.iter_rows(min_row=4, values_only=True)
                    if row[0] == "001"
                )
                replacement = ada_row[header_map["LA1 Replacement"] - 1]

        la1_scores = pd.Series([0.8, 1.0])
        la2_scores = pd.Series([0.9, 0.6, 1.0])
        final_scores = pd.Series([0.8, 0.7, 1.0])
        ada_future_z = [
            (0.9 - la2_scores.mean()) / la2_scores.std(ddof=1),
            (0.8 - final_scores.mean()) / final_scores.std(ddof=1),
        ]
        expected = la1_scores.mean() + la1_scores.std(ddof=1) * pd.Series(ada_future_z).mean()

        self.assertAlmostEqual(replacement, round(expected, 4))

    def test_category_scores_rounds_and_sizes_exam_columns(self):
        df = pd.DataFrame({
            "Student": ["Ada"],
            "SIS User ID": ["001"],
            "la1": [0.123456],
            "la2": [0.987654],
            "final": [0.555555],
            "la1_revised": [0.234567],
        })

        with ConfigPatch(OUTPUT_SCORE_DECIMAL_PLACES=3):
            rounded = generate_gradebook.round_scores(
                df,
                extra_score_cols=generate_gradebook._category_score_columns(df.columns),
            )

            self.assertEqual(rounded.loc[0, "la1"], 0.1235)
            self.assertEqual(rounded.loc[0, "la2"], 0.9877)
            self.assertEqual(rounded.loc[0, "final"], 0.5556)

            workbook = openpyxl.Workbook()
            worksheet = workbook.active
            worksheet.title = config.SHEET_CATEGORY_SCORES
            worksheet.append(list(rounded.columns))
            worksheet.append(list(rounded.iloc[0]))

            generate_gradebook.format_excel_sheet(worksheet, config.SHEET_CATEGORY_SCORES)

        header_map = {
            cell.value: index + 1
            for index, cell in enumerate(worksheet[1])
        }
        for column_name in ["la1", "la2", "final"]:
            col_idx = header_map[column_name]
            self.assertEqual(
                worksheet.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width,
                8,
            )
            self.assertEqual(
                worksheet.cell(row=2, column=col_idx).number_format,
                "0.###",
            )

    def test_round_scores_uses_configured_output_precision(self):
        df = pd.DataFrame({
            "Student": ["Ada"],
            "SIS User ID": ["001"],
            "overall": [0.123456],
            "overall_revised": [0.987654],
            "zscore": [1.23456],
        })

        with ConfigPatch(OUTPUT_SCORE_DECIMAL_PLACES=2):
            rounded = generate_gradebook.round_scores(df)

            workbook = openpyxl.Workbook()
            worksheet = workbook.active
            worksheet.title = config.SHEET_SUMMARY
            worksheet.append(list(rounded.columns))
            worksheet.append(list(rounded.iloc[0]))
            generate_gradebook.format_excel_sheet(worksheet, config.SHEET_SUMMARY)

        self.assertEqual(rounded.loc[0, "overall"], 0.123)
        self.assertEqual(rounded.loc[0, "overall_revised"], 0.988)
        self.assertEqual(worksheet.cell(row=2, column=3).number_format, "0.##")

    def test_learning_assessment_detail_rounds_numbered_la_scores(self):
        df = pd.DataFrame({
            "Student": ["Ada"],
            "SIS User ID": ["001"],
            "la1": [8.123456789],
            "la1_revised": [8.987654321],
            "la1_max": [10.123456789],
            "la2": [7.555555555],
            "la2_revised": [7.444444444],
            "final": [9.333333333],
            "final_max": [10.123456789],
        })

        with ConfigPatch(OUTPUT_SCORE_DECIMAL_PLACES=3):
            rounded = generate_gradebook.round_scores(
                df,
                extra_score_cols=generate_gradebook._learning_assessment_score_columns(df.columns),
            )

            workbook = openpyxl.Workbook()
            worksheet = workbook.active
            worksheet.title = config.SHEET_LEARNING_ASSESSMENTS
            worksheet.append(list(rounded.columns))
            worksheet.append(list(rounded.iloc[0]))
            generate_gradebook.format_excel_sheet(worksheet, config.SHEET_LEARNING_ASSESSMENTS)

        self.assertEqual(rounded.loc[0, "la1"], 8.1235)
        self.assertEqual(rounded.loc[0, "la1_revised"], 8.9877)
        self.assertEqual(rounded.loc[0, "la2"], 7.5556)
        self.assertEqual(rounded.loc[0, "final"], 9.3333)
        self.assertEqual(rounded.loc[0, "la1_max"], 10.123456789)
        self.assertNotIn("final_revised", rounded.columns)

        header_map = {
            cell.value: index + 1
            for index, cell in enumerate(worksheet[1])
        }
        self.assertEqual(worksheet.cell(row=2, column=header_map["la1"]).number_format, "0.###")
        self.assertEqual(worksheet.cell(row=2, column=header_map["la1_revised"]).number_format, "0.###")
        self.assertEqual(worksheet.cell(row=2, column=header_map["final"]).number_format, "0.###")
        self.assertNotEqual(worksheet.cell(row=2, column=header_map["la1_max"]).number_format, "0.###")

    def test_exam_replacement_uses_revised_la_distributions(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                config.GRADESCOPE_TOTAL_COL: [0.0, 8.0, 10.0],
                config.GRADESCOPE_MAX_COL: [10.0, 10.0, 10.0],
                "Problem 1 (10 pts)": [0.0, 8.0, 10.0],
            }),
            "la_1_reflection": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                "Problem 1 (10 pts)": [0.0, 5.0, 5.0],
            }),
            "la_1_problems": [("1", 10.0)],
            "la_2": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                config.GRADESCOPE_TOTAL_COL: [6.0, 8.0, 10.0],
                config.GRADESCOPE_MAX_COL: [10.0, 10.0, 10.0],
                "Problem 1 (10 pts)": [6.0, 8.0, 10.0],
            }),
            "la_2_reflection": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                "Problem 1 (10 pts)": [5.0, 0.0, 5.0],
            }),
            "la_2_problems": [("1", 10.0)],
            "final": gradescope_df(["001", "002", "003"], [9.0, 6.0, 10.0], [10.0, 10.0, 10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(
                MISSING_SCORES_FILE=missing_file,
                DEBUG_LEVEL=0,
                N_LEARNING_ASSESSMENTS=2,
                LA_POINTS_BACK_FRACTIONS={1: 0.50, 2: 0.50},
            ):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                header_map = {value: index + 1 for index, value in enumerate(headers)}
                ada_row = next(
                    row for row in worksheet.iter_rows(min_row=4, values_only=True)
                    if row[0] == "001"
                )
                replacement = ada_row[header_map["LA1 Replacement"] - 1]

        revised_la1_scores = pd.Series([0.9, 1.0])
        revised_la2_scores = pd.Series([0.8, 0.8, 1.0])
        final_scores = pd.Series([0.9, 0.6, 1.0])
        ada_future_z = [
            (0.8 - revised_la2_scores.mean()) / revised_la2_scores.std(ddof=1),
            (0.9 - final_scores.mean()) / final_scores.std(ddof=1),
        ]
        expected = revised_la1_scores.mean() + revised_la1_scores.std(ddof=1) * pd.Series(ada_future_z).mean()

        self.assertAlmostEqual(replacement, round(expected, 4))

    def test_exam_replacement_uses_problem_column_points_when_max_points_missing(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                config.GRADESCOPE_TOTAL_COL: [0.0, 8.0, 10.0],
                "Problem 1 (10 pts)": [0.0, 8.0, 10.0],
            }),
            "la_2": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                config.GRADESCOPE_TOTAL_COL: [9.0, 6.0, 10.0],
                "Problem 1 (10 pts)": [9.0, 6.0, 10.0],
            }),
            "final": pd.DataFrame({
                config.GRADESCOPE_SID_COL: ["001", "002", "003"],
                config.GRADESCOPE_TOTAL_COL: [8.0, 7.0, 10.0],
                "Problem 1 (10 pts)": [8.0, 7.0, 10.0],
            }),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                header_map = {value: index + 1 for index, value in enumerate(headers)}
                ada_row = next(
                    row for row in worksheet.iter_rows(min_row=4, values_only=True)
                    if row[0] == "001"
                )

        self.assertIsNotNone(ada_row[header_map["LA1 Replacement"] - 1])

    def test_exam_replacement_uses_source_data_when_existing_marker_is_blank(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": gradescope_df(["001", "002", "003"], [0.0, 8.0, 10.0], [10.0, 10.0, 10.0]),
            "la_2": gradescope_df(["001", "002", "003"], [9.0, 6.0, 10.0], [10.0, 10.0, 10.0]),
            "final": gradescope_df(["001", "002", "003"], [8.0, 7.0, 10.0], [10.0, 10.0, 10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                la1_col = headers.index("LA1") + 1
                ada_row_index = next(
                    row_idx for row_idx in range(4, worksheet.max_row + 1)
                    if worksheet.cell(row=row_idx, column=1).value == "001"
                )
                worksheet.cell(row=ada_row_index, column=la1_col).value = None
                workbook.save(missing_file)

                load_data.manage_missing_scores(la_data, {}, roster)

                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                replacement_col = headers.index("LA1 Replacement") + 1
                ada_row = next(
                    row for row in worksheet.iter_rows(min_row=4, values_only=True)
                    if row[0] == "001"
                )

        self.assertIsNotNone(ada_row[replacement_col - 1])

    def test_exam_replacement_matches_sid_by_numeric_fallback(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": gradescope_df(["1", "2", "3"], [8.0, 7.0, 9.0], [10.0, 10.0, 10.0]),
            "la_2": gradescope_df(["1", "2", "3"], [0.0, 6.0, 10.0], [10.0, 10.0, 10.0]),
            "final": gradescope_df(["1", "2", "3"], [8.0, 7.0, 10.0], [10.0, 10.0, 10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                header_map = {value: index + 1 for index, value in enumerate(headers)}
                ada_row = next(
                    row for row in worksheet.iter_rows(min_row=4, values_only=True)
                    if row[0] == "001"
                )
                replacement = ada_row[header_map["LA2 Replacement"] - 1]
                displayed_final = ada_row[header_map["Final"] - 1]

        la2_scores = pd.Series([0.6, 1.0])
        final_scores = pd.Series([0.8, 0.7, 1.0])
        final_zscore = (0.8 - final_scores.mean()) / final_scores.std(ddof=1)
        expected = min(la2_scores.mean() + la2_scores.std(ddof=1) * final_zscore, 1.0)

        self.assertIsNone(displayed_final)
        self.assertAlmostEqual(replacement, round(expected, 4))

    def test_replacement_score_uses_numeric_sid_fallback_for_future_scores(self):
        scores_by_key = {
            "la_1": pd.Series([0.8, 1.0], index=["2", "3"]),
            "la_2": pd.Series([0.6, 1.0], index=["2", "3"]),
            "final": pd.Series([0.8, 0.7, 1.0], index=["1", "2", "3"]),
        }
        stats_by_key = {
            key: load_data._score_stats(scores)
            for key, scores in scores_by_key.items()
        }

        with ConfigPatch(N_LEARNING_ASSESSMENTS=2):
            replacement = load_data._replacement_score_for_missing_la(
                "001",
                2,
                scores_by_key,
                stats_by_key,
            )

        final_scores = scores_by_key["final"]
        final_zscore = (0.8 - final_scores.mean()) / final_scores.std(ddof=1)
        la2_scores = scores_by_key["la_2"]
        expected = la2_scores.mean() + la2_scores.std(ddof=1) * final_zscore

        self.assertAlmostEqual(replacement, expected)

    def test_exam_replacement_remains_after_manual_score_is_copied(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": gradescope_df(["001", "002", "003"], [0.0, 8.0, 10.0], [10.0, 10.0, 10.0]),
            "la_2": gradescope_df(["001", "002", "003"], [9.0, 6.0, 10.0], [10.0, 10.0, 10.0]),
            "final": gradescope_df(["001", "002", "003"], [8.0, 7.0, 10.0], [10.0, 10.0, 10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                la1_col = headers.index("LA1") + 1
                replacement_col = headers.index("LA1 Replacement") + 1
                ada_row_index = next(
                    row_idx for row_idx in range(4, worksheet.max_row + 1)
                    if worksheet.cell(row=row_idx, column=1).value == "001"
                )
                replacement = worksheet.cell(row=ada_row_index, column=replacement_col).value

                workbook = openpyxl.load_workbook(missing_file)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                worksheet.cell(row=ada_row_index, column=la1_col).value = replacement
                workbook.save(missing_file)

                load_data.manage_missing_scores(la_data, {}, roster)

                workbook = openpyxl.load_workbook(missing_file, data_only=True)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                rerun_replacement = worksheet.cell(row=ada_row_index, column=replacement_col).value

        self.assertIsNotNone(rerun_replacement)
        self.assertAlmostEqual(rerun_replacement, replacement)
        self.assertAlmostEqual(float(la_data["la_1"].loc[0, config.GRADESCOPE_TOTAL_COL]), replacement * 10.0)

    def test_exam_replacement_suggestions_are_not_applied_as_manual_scores(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben", "Cy"],
            "SIS User ID": ["001", "002", "003"],
            "SIS Login ID": ["ada", "ben", "cy"],
        })
        la_data = {
            "la_1": gradescope_df(["001", "002", "003"], [0.0, 8.0, 10.0], [10.0, 10.0, 10.0]),
            "la_2": gradescope_df(["001", "002", "003"], [9.0, 6.0, 10.0], [10.0, 10.0, 10.0]),
            "final": gradescope_df(["001", "002", "003"], [8.0, 7.0, 10.0], [10.0, 10.0, 10.0]),
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = os.path.join(tmpdir, "missing_scores.xlsx")
            with ConfigPatch(MISSING_SCORES_FILE=missing_file, DEBUG_LEVEL=0, N_LEARNING_ASSESSMENTS=2):
                load_data.manage_missing_scores(la_data, {}, roster)

                import openpyxl
                workbook = openpyxl.load_workbook(missing_file)
                worksheet = workbook[config.MISSING_EXAMS_SHEET]
                headers = [cell.value for cell in worksheet[1]]
                replacement_col = headers.index("LA1 Replacement") + 1
                ada_row = next(
                    row_idx for row_idx in range(4, worksheet.max_row + 1)
                    if worksheet.cell(row=row_idx, column=1).value == "001"
                )
                worksheet.cell(row=ada_row, column=replacement_col).value = 0.75
                workbook.save(missing_file)

                load_data.manage_missing_scores(la_data, {}, roster)

        self.assertAlmostEqual(float(la_data["la_1"].loc[0, config.GRADESCOPE_TOTAL_COL]), 0.0)

    def test_automatic_attendance_uses_abbreviated_activity_columns(self):
        roster = pd.DataFrame({
            "Student": ["Ada", "Ben"],
            "SIS User ID": ["001", "002"],
            "SIS Login ID": ["ada", "ben"],
        })
        gradescope_main = pd.DataFrame({
            config.GRADESCOPE_SID_COL: ["1", "2"],
            "Activity Sheet 1 - Submission Time": ["2026-01-01 10:00", "2026-01-01 10:00"],
            "Activity Sheet 2 - Submission Time": ["", "2026-01-08 10:00"],
        })
        original_loader = load_data.load_gradescope_main_export
        load_data.load_gradescope_main_export = lambda: gradescope_main

        try:
            with ConfigPatch(
                ATTENDANCE_ACTIVITY_SHEET_COUNT=2,
                ATTENDANCE_ALLOWED_NON_GROUP_OR_BLANK=0,
                DEBUG_LEVEL=0,
            ):
                attendance = load_data.build_gradescope_activity_attendance(roster)
        finally:
            load_data.load_gradescope_main_export = original_loader

        self.assertIn("as1", attendance.columns)
        self.assertIn("as2", attendance.columns)
        self.assertNotIn("Activity Sheet 1", attendance.columns)
        self.assertEqual(attendance.loc[0, "as1"], 2)
        self.assertEqual(attendance.loc[0, "as2"], 0)
        self.assertAlmostEqual(attendance.loc[0, "attendance"], 0.5)

    def test_manual_missing_score_rejects_raw_points(self):
        source = gradescope_df(["001"], [0.0], [10.0])

        updated = load_data._upsert_manual_assignment_score(source, "001", "001", 8.0)

        self.assertAlmostEqual(float(updated.loc[0, config.GRADESCOPE_TOTAL_COL]), 0.0)

    def test_reading_quiz_column_match_accepts_canvas_assignment_suffix(self):
        columns = ["Student", "RQ1 (123456)", "RQ 2 (234567)"]

        self.assertEqual(
            load_data._find_canvas_assignment_column(columns, "RQ1"),
            "RQ1 (123456)",
        )
        self.assertEqual(
            load_data._find_canvas_assignment_column(columns, "RQ 2"),
            "RQ 2 (234567)",
        )

    def test_reading_quiz_column_match_tolerates_canvas_spacing_difference(self):
        columns = ["Student", "ID", "SIS User ID", "RQ1 (751621)", "RQ2 (751616)"]

        self.assertEqual(
            load_data._find_canvas_assignment_column(columns, "RQ 1"),
            "RQ1 (751621)",
        )
        self.assertEqual(
            load_data._find_canvas_assignment_column(columns, "RQ2"),
            "RQ2 (751616)",
        )

    def test_canvas_assignment_column_match_tolerates_case_and_punctuation(self):
        columns = [
            "Student",
            "Problem Set 1: Sub-skills (766054)",
            "PROBLEM SET 2 - SUBSKILLS (770926)",
        ]

        self.assertEqual(
            load_data._find_canvas_assignment_column(columns, "problem set 1 subskills"),
            "Problem Set 1: Sub-skills (766054)",
        )
        self.assertEqual(
            load_data._find_canvas_assignment_column(columns, "Problem Set 2: Sub-skills"),
            "PROBLEM SET 2 - SUBSKILLS (770926)",
        )

    def test_reading_quiz_column_match_prefers_exact_name(self):
        columns = ["Student", "RQ1", "RQ1 (123456)"]

        self.assertEqual(load_data._find_canvas_assignment_column(columns, "RQ1"), "RQ1")

    def test_canvas_header_row_detection_skips_posting_policy_row(self):
        raw = pd.DataFrame([
            ["Student", "ID", "SIS User ID", "RQ1 (751621)"],
            ["", "", "", "Manual Posting"],
            ["Points Possible", "", "", 1],
            ["Ada", "10", "001", 1],
        ])

        self.assertEqual(load_data._find_canvas_export_column_header_row(raw, 2), 0)

    def test_canvas_header_row_detection_handles_no_posting_policy_row(self):
        raw = pd.DataFrame([
            ["Student", "ID", "SIS User ID", "RQ1 (751621)"],
            ["Points Possible", "", "", 1],
            ["Ada", "10", "001", 1],
        ])

        self.assertEqual(load_data._find_canvas_export_column_header_row(raw, 1), 0)

    def test_load_reading_quizzes_normalizes_variable_point_values_equally(self):
        rows = [
            ["Student", "ID", "SIS User ID", "SIS Login ID", "Section", "SU ID", "RQ1 (751621)", "RQ2 (751616)"],
            ["", "", "", "", "", "", "Manual Posting", "Manual Posting"],
            ["Points Possible", "", "", "", "", "", 2, 10],
            ["Ada", "10", "001", "ada", "A", "001", 2, 5],
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            canvas_file = os.path.join(tmpdir, "course_2026-01-01T0100.csv")
            pd.DataFrame(rows).to_csv(canvas_file, header=False, index=False)

            with ConfigPatch(
                CANVAS_PATH=tmpdir,
                RQ_ENABLED=True,
                N_READING_QUIZZES=2,
                RQ_ASSIGNMENT_PATTERN="RQ {i}",
            ):
                result = load_data.load_reading_quizzes()

        self.assertEqual(result["SIS User ID"].tolist(), ["001"])
        self.assertAlmostEqual(result.loc[0, "rq_1"], 1.0)
        self.assertAlmostEqual(result.loc[0, "rq_2"], 0.5)

    def test_reading_quiz_category_score_matches_leading_zero_sid_and_uses_equal_mean(
            self
        ):
        pset_df = pd.DataFrame({
            "SIS User ID": ["00123"],
            "ps1": [0.0],
            "ps1_revised": [0.0],
            "ps1_max": [0.0],
        })
        la_df = pd.DataFrame({"SIS User ID": ["00123"]})
        attendance_df = pd.DataFrame({"SIS User ID": ["00123"], "attendance": [0.0]})
        rq_df = pd.DataFrame({
            "SIS User ID": ["123"],
            "rq_1": [1.0],
            "rq_2": [0.5],
        })

        with ConfigPatch(N_PROBLEM_SETS=1, PSET_DROP_LOWEST=False):
            result = process_grades.calculate_category_scores(pset_df, la_df, attendance_df, rq_df)

        self.assertAlmostEqual(result.loc[0, "rq"], 0.75)

    def test_load_problem_set_subskills_normalizes_each_canvas_assignment(self):
        rows = [
            ["Student", "ID", "SIS User ID", "SIS Login ID", "Section", "SU ID",
             "Problem Set 1: Sub-skills (766054)", "Problem Set 2 - Subskills (770926)"],
            ["", "", "", "", "", "", "Manual Posting", "Manual Posting"],
            ["Points Possible", "", "", "", "", "", 7, 4],
            ["Ada", "10", "001", "ada", "A", "001", 7, 2],
            [config.CANVAS_TEST_STUDENT_NAME, "11", "002", "test", "A", "002", 7, 4],
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            canvas_file = os.path.join(tmpdir, "course_2026-01-01T0100.csv")
            pd.DataFrame(rows).to_csv(canvas_file, header=False, index=False)

            with ConfigPatch(
                CANVAS_PATH=tmpdir,
                PSET_SUBSKILLS_ENABLED=True,
                N_PSET_SUBSKILLS=2,
                PSET_SUBSKILLS_ASSIGNMENT_PATTERN="Problem Set {i}: Sub-skills",
            ):
                result = load_data.load_problem_set_subskills()

        result_columns = result.columns.tolist()
        self.assertEqual(result_columns, ["SIS User ID", "pset_subskill_1", "pset_subskill_2"])
        self.assertEqual(result["SIS User ID"].tolist(), ["001"])
        self.assertAlmostEqual(result.loc[0, "pset_subskill_1"], 1.0)
        self.assertAlmostEqual(result.loc[0, "pset_subskill_2"], 0.5)

    def test_problem_set_subskills_split_problem_set_weight(self):
        pset_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "ps1": [8.0],
            "ps1_revised": [8.0],
            "ps1_max": [10.0],
        })
        la_df = pd.DataFrame({"SIS User ID": ["001"]})
        attendance_df = pd.DataFrame({"SIS User ID": ["001"], "attendance": [0.0]})
        subskills_df = pd.DataFrame({
            "SIS User ID": ["001"],
            "pset_subskill_1": [1.0],
            "pset_subskill_2": [1.0],
        })

        with ConfigPatch(
            N_LEARNING_ASSESSMENTS=0,
            PSET_DROP_LOWEST=False,
            PSET_SUBSKILLS_ENABLED=True,
            PSET_SUBSKILLS_WEIGHT_FRACTION=0.05,
            WEIGHTS={
                "problem_sets": 0.30,
                "final": 0.0,
                "attendance": 0.0,
                "reading_quizzes": 0.0,
            },
        ):
            category_scores = process_grades.calculate_category_scores(
                pset_df,
                la_df,
                attendance_df,
                None,
                pset_subskills_df=subskills_df,
            )
            overall = process_grades.calculate_overall_grade(category_scores)

        self.assertAlmostEqual(category_scores.loc[0, "pset_revised"], 0.8)
        self.assertAlmostEqual(category_scores.loc[0, "pset_subskills"], 1.0)
        self.assertAlmostEqual(overall.loc[0, "overall_revised"], 0.81)

    def test_z_scores_use_revised_scores_and_generic_column_name(self):
        overall_df = pd.DataFrame({
            "SIS User ID": ["001", "002", "003"],
            "overall": [0.5, 0.5, 1.0],
            "overall_revised": [0.6, 0.8, 1.0],
        })

        with ConfigPatch(Z_SCORE_THRESHOLD=0.5):
            result = process_grades.calculate_z_scores(overall_df)

        self.assertIn("zscore", result.columns)
        self.assertNotIn("zscore_revised", result.columns)
        self.assertAlmostEqual(result.loc[0, "zscore"], -1.0)
        self.assertAlmostEqual(result.loc[1, "zscore"], 0.0)
        self.assertAlmostEqual(result.loc[2, "zscore"], 1.0)
        self.assertAlmostEqual(result.loc[0, "mean_excl_below50"], 0.8)
        self.assertAlmostEqual(result.loc[0, "std_excl_below50"], 0.2)

    def test_inspect_student_zscore_fallback_returns_scalar(self):
        student_overall = pd.DataFrame({"zscore": [1.23456]})

        z_score = _first_available_value(student_overall, ("zscore_revised", "zscore"))

        self.assertEqual(f"{z_score:.3f}", "1.235")

    def test_extra_credit_none_paths_do_not_load_roster(self):
        original_loader = load_data.load_student_roster
        load_data.load_student_roster = lambda: (_ for _ in ()).throw(AssertionError("roster loaded"))
        try:
            with ConfigPatch(PSET_EXTRA_CREDIT_CSV=None, LA_EXTRA_CREDIT_CSV="None"):
                self.assertEqual(load_data.load_extra_credit(), (None, None))
        finally:
            load_data.load_student_roster = original_loader

    def test_validate_config_reports_zero_total_weight(self):
        cfg = SimpleNamespace(**{name: getattr(config, name) for name in dir(config) if name.isupper()})
        cfg.WEIGHTS = {key: 0.0 for key in config.WEIGHTS}

        with self.assertRaisesRegex(ValueError, "At least one configured grade weight"):
            validation.validate_config(cfg)

    def test_validate_config_rejects_la_weight_beyond_configured_count(self):
        cfg = SimpleNamespace(**{name: getattr(config, name) for name in dir(config) if name.isupper()})
        cfg.N_LEARNING_ASSESSMENTS = 2
        cfg.WEIGHTS = dict(config.WEIGHTS)
        cfg.WEIGHTS["la_3"] = 0.10

        with self.assertRaisesRegex(ValueError, "WEIGHTS contains 'la_3'"):
            validation.validate_config(cfg)

    def test_verify_gradescope_files_prints_configured_third_la(self):
        weights = dict(config.WEIGHTS)
        weights["la_3"] = 0.10

        with tempfile.TemporaryDirectory() as tmpdir:
            with ConfigPatch(
                BASE_PATH=tmpdir,
                CANVAS_PATH=tmpdir,
                GRADESCOPE_PATH=tmpdir,
                OUTPUT_PATH=tmpdir,
                N_LEARNING_ASSESSMENTS=3,
                WEIGHTS=weights,
            ):
                output = StringIO()
                with redirect_stdout(output):
                    verify_gradescope_files.verify_gradescope_files()

        text = output.getvalue()
        self.assertIn("Configured midterm LAs: 3", text)
        self.assertIn("LA3:", text)
        self.assertIn("Learning_Assessment_3_scores.csv", text)

    def test_debug_diagnostics_reports_aggregate_health_without_rows(self):
        df = pd.DataFrame({
            "SIS User ID": ["001", "002", "003"],
            "ps1": [0.0, 8.0, None],
            "ps1_revised": [0.0, 9.0, 0.0],
        })

        lines = debug_diagnostics.diagnostic_lines(
            "synthetic_psets",
            df,
            id_column="SIS User ID",
        )
        text = "\n".join(lines)

        self.assertIn("rows=3, cols=3", text)
        self.assertIn("unique_ids=3", text)
        self.assertIn("ps1: valid=2", text)
        self.assertIn("ps1_revised: valid=3", text)
        self.assertNotIn("001", text)
        self.assertNotIn("002", text)
        self.assertNotIn("003", text)

    def test_debug_diagnostics_flags_all_zero_columns(self):
        df = pd.DataFrame({"score": [0.0, 0.0, 0.0]})

        lines = debug_diagnostics.diagnostic_lines(
            "zero_scores",
            df,
            score_columns=["score"],
        )

        self.assertIn("WARNING all numeric values are zero", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
