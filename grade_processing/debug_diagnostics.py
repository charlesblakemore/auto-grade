"""Privacy-conscious debug summaries for grade calculation tables."""

import pandas as pd


def _format_number(value):
    if pd.isna(value):
        return "n/a"
    return f"{float(value):.4g}"


def _score_columns(df, score_columns=None):
    if df is None or not hasattr(df, "columns"):
        return []
    if score_columns is not None:
        return [col for col in score_columns if col in df.columns]
    return [
        col for col in df.columns
        if (
            str(col).endswith("_revised")
            or str(col).endswith("_max")
            or str(col) in {
                "Total Score",
                "Max Points",
                "overall",
                "pset",
                "la",
                "attendance",
                "rq",
                "revision_benefit",
            }
            or str(col).startswith(("ps", "la"))
            or str(col) == "final"
        )
    ]


def diagnostic_lines(
        label, df, score_columns=None, id_column=None
    ):
    """Return aggregate debug lines without row-level student data."""
    prefix = f"DEBUG: {label}"

    if df is None:
        return [f"{prefix}: None"]
    if not hasattr(df, "shape") or not hasattr(df, "columns"):
        return [f"{prefix}: unsupported object type={type(df).__name__}"]

    rows, cols = df.shape
    lines = [f"{prefix}: rows={rows}, cols={cols}"]

    if id_column and id_column in df.columns:
        ids = df[id_column].astype(str).str.strip()
        nonempty_ids = ids[ids != ""]
        duplicate_ids = int(nonempty_ids.duplicated(keep=False).sum())
        lines.append(
            f"{prefix}: id_column={id_column}, nonempty_ids={len(nonempty_ids)}, "
            f"unique_ids={nonempty_ids.nunique()}, duplicate_id_rows={duplicate_ids}"
        )
    elif id_column:
        lines.append(f"{prefix}: id_column={id_column} missing")

    cols_to_check = _score_columns(df, score_columns)
    if not cols_to_check:
        lines.append(f"{prefix}: no score columns available for diagnostics")
        return lines

    lines.append(f"{prefix}: score_columns={len(cols_to_check)}")

    for col in cols_to_check:
        numeric = pd.to_numeric(df[col], errors="coerce")
        total = len(numeric)
        valid = numeric.dropna()
        nan_or_non_numeric = total - len(valid)
        zero_count = int((valid == 0).sum())
        nonzero_count = int((valid != 0).sum())
        negative_count = int((valid < 0).sum())
        positive_count = int((valid > 0).sum())

        if valid.empty:
            stats = "valid=0"
        else:
            stats = (
                f"valid={len(valid)}, zero={zero_count}, nonzero={nonzero_count}, "
                f"positive={positive_count}, negative={negative_count}, "
                f"nan_or_non_numeric={nan_or_non_numeric}, "
                f"min={_format_number(valid.min())}, max={_format_number(valid.max())}, "
                f"mean={_format_number(valid.mean())}"
            )

        warning = ""
        if total > 0 and len(valid) == 0:
            warning = " WARNING all values are non-numeric or NaN"
        elif len(valid) > 0 and nonzero_count == 0:
            warning = " WARNING all numeric values are zero"

        lines.append(f"{prefix}: {col}: {stats}{warning}")

    return lines


def print_diagnostics(
        label, df, score_columns=None, id_column=None
    ):
    for line in diagnostic_lines(label, df, score_columns=score_columns, id_column=id_column):
        print(line)


def print_mapping_diagnostics(
        label, data_map, score_columns=None, id_column=None
    ):
    print(f"DEBUG: {label}: entries={len(data_map or {})}")
    for key, value in (data_map or {}).items():
        print_diagnostics(f"{label}.{key}", value, score_columns=score_columns, id_column=id_column)
