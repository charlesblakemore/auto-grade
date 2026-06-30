#!/usr/bin/env python3
"""Move restricted grade files out of this project tree and back again.

Default mode moves private-data files from the project root plus the canvas/,
gradescope/, and extra_credit/ directories into a sibling ../<project>_tmp/
tree. Passing "copyback" reverses that operation and removes the temporary
directory if nothing is left in it.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
TMP_DIR = ROOT.parent / f"{ROOT.name}_tmp"
SUBDIRS = ("canvas", "gradescope", "extra_credit")
EXTENSIONS = {".csv", ".tsv", ".xlsx", ".xls", ".xlsm", ".ods", ".zip"}


def display(path: Path) -> str:
    """Return a compact path relative to this project when possible."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        try:
            return str(path.relative_to(ROOT.parent))
        except ValueError:
            return str(path)


def grade_files(directory: Path) -> list[Path]:
    """Return private-data files directly inside one managed directory."""
    if not directory.exists():
        print(f"Skipping missing directory: {display(directory)}")
        return []
    if not directory.is_dir():
        print(f"Skipping non-directory path: {display(directory)}")
        return []

    return sorted(
        (
            path
            for path in directory.iterdir()
            if path.is_file() and path.suffix.lower() in EXTENSIONS
        ),
        key=lambda path: path.name.lower(),
    )


def move_file(source: Path, destination: Path) -> bool:
    if not source.exists():
        print(f"Missing source, skipped: {display(source)}")
        return False
    if destination.exists():
        print(f"Destination exists, skipped: {display(destination)}")
        return False

    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(destination))
    print(f"Moved: {display(source)} -> {display(destination)}")
    return True


def move_out() -> int:
    moved = 0

    for source in grade_files(ROOT):
        moved += int(move_file(source, TMP_DIR / source.name))

    for subdir in SUBDIRS:
        for source in grade_files(ROOT / subdir):
            moved += int(move_file(source, TMP_DIR / subdir / source.name))

    print(f"Done. Files moved: {moved}")
    return 0


def copyback() -> int:
    if not TMP_DIR.exists():
        print(f"Nothing to copy back; missing directory: {display(TMP_DIR)}")
        return 0
    if not TMP_DIR.is_dir():
        print(f"Cannot copy back; not a directory: {display(TMP_DIR)}")
        return 1

    moved = 0

    for source in grade_files(TMP_DIR):
        moved += int(move_file(source, ROOT / source.name))

    for subdir in SUBDIRS:
        for source in grade_files(TMP_DIR / subdir):
            moved += int(move_file(source, ROOT / subdir / source.name))

    print(f"Done. Files moved back: {moved}")
    cleanup_tmp_dir()
    return 0


def cleanup_tmp_dir() -> None:
    for directory in sorted(
        (path for path in TMP_DIR.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        try:
            directory.rmdir()
        except OSError:
            pass

    try:
        TMP_DIR.rmdir()
    except OSError:
        print(f"Temporary directory not removed; files remain in: {display(TMP_DIR)}")
    else:
        print(f"Removed temporary directory: {display(TMP_DIR)}")


def parse_args() -> argparse.Namespace:
    extensions = ", ".join(sorted(EXTENSIONS))
    tmp_dir_label = f"../{TMP_DIR.name}"
    parser = argparse.ArgumentParser(
        description=(
            f"Move private-data files ({extensions}) from this grade project "
            f"into sibling {tmp_dir_label}, or pass 'copyback' to move them back."
        )
    )
    parser.add_argument(
        "action",
        nargs="?",
        choices=("moveout", "copyback"),
        default="moveout",
        help=f"Use copyback to restore files from {tmp_dir_label}. Defaults to moveout.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return copyback() if args.action == "copyback" else move_out()


if __name__ == "__main__":
    sys.exit(main())
