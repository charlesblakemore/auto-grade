"""

Utility script to verify which Gradescope files are present.
"""


import os
import re

import config
from grade_processing import validation


def _natural_sort_key(filename):
    """
    Sort filenames in human numeric order so PS10 appears after PS9.
    """
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r'(\d+)', filename)
    ]


def verify_gradescope_files():
    """

    Check which expected Gradescope files exist.
    """

    print("=" * 80)
    print("GRADESCOPE FILES VERIFICATION")
    print("=" * 80)
    print()

    try:
        validation.validate_config()
    except ValueError as e:
        print(e)
        return

    if not os.path.exists(config.GRADESCOPE_PATH):
        print(f"ERROR: Gradescope path not found: {config.GRADESCOPE_PATH}")
        return

    # Check main grades file
    main_file = os.path.join(config.GRADESCOPE_PATH, config.GRADESCOPE_MAIN_FILE)
    print(f"Main grades file: {config.GRADESCOPE_MAIN_FILE}")
    print(f"  {'✓ Found' if os.path.exists(main_file) else '✗ NOT FOUND'}")
    print()

    # Check problem sets
    print("PROBLEM SETS")
    print("-" * 40)
    for i in range(1, config.N_PROBLEM_SETS + 1):
        pset_file = config.PSET_PATTERN.format(i=i)
        pset_refl_file = config.PSET_REFLECTION_PATTERN.format(i=i)

        pset_path = os.path.join(config.GRADESCOPE_PATH, pset_file)
        pset_refl_path = os.path.join(config.GRADESCOPE_PATH, pset_refl_file)

        print(f"PS{i}:")
        print(f"  Main:       {'✓' if os.path.exists(pset_path) else '✗'} {pset_file}")
        print(f"  Reflection: {'✓' if os.path.exists(pset_refl_path) else '✗'} {pset_refl_file}")

    print()

    # Check learning assessments
    print("LEARNING ASSESSMENTS")
    print("-" * 40)
    print(f"Configured midterm LAs: {config.N_LEARNING_ASSESSMENTS}")
    for i in range(1, config.N_LEARNING_ASSESSMENTS + 1):
        la_file = config.LA_PATTERN.format(i=i)
        la_refl_file = config.LA_REFLECTION_PATTERN.format(i=i)

        la_path = os.path.join(config.GRADESCOPE_PATH, la_file)
        la_refl_path = os.path.join(config.GRADESCOPE_PATH, la_refl_file)

        print(f"LA{i}:")
        print(f"  Main:       {'✓' if os.path.exists(la_path) else '✗'} {la_file}")
        print(f"  Reflection: {'✓' if os.path.exists(la_refl_path) else '✗'} {la_refl_file}")

    print()

    # Check final
    final_file = config.FINAL_PATTERN
    final_path = os.path.join(config.GRADESCOPE_PATH, final_file)
    print(f"FINAL EXAM")
    print("-" * 40)
    print(f"  {'✓' if os.path.exists(final_path) else '✗'} {final_file}")
    print()

    # List all CSV files in directory
    print("ALL CSV FILES IN GRADESCOPE DIRECTORY")
    print("-" * 40)
    all_files = [f for f in os.listdir(config.GRADESCOPE_PATH) if f.endswith('.csv')]
    all_files.sort(key=_natural_sort_key)

    if all_files:
        for f in all_files:
            print(f"  {f}")
    else:
        print("  No CSV files found")

    print()

if __name__ == "__main__":
    verify_gradescope_files()
