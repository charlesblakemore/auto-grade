"""Shared SID normalization and matching helpers."""

import re

import pandas as pd


def normalize_sid(value):
    """Normalize SID-like values while preserving meaningful leading zeros."""
    try:
        if pd.isna(value):
            return ''
    except Exception:
        pass
    try:
        text = str(value).strip()
    except Exception:
        text = ''
    return re.sub(r'\.0+$', '', text)


def sid_numeric_key(value):
    """Return a leading-zero-insensitive numeric key, or None for nonnumeric SIDs."""
    text = normalize_sid(value)
    if re.fullmatch(r'\d+', text):
        return str(int(text))
    return None


def unique_index_map(keys):
    """Return key -> row-index, marking duplicate keys as unusable with None."""
    index_map = {}
    for idx, key in keys.items():
        if not key:
            continue
        if key in index_map:
            index_map[key] = None
        else:
            index_map[key] = idx
    return index_map


def sid_match_mask(df, sid_value, sid_column):
    """Return a mask for rows whose SID matches exactly or by numeric fallback."""
    if df is None or sid_column not in df.columns:
        index = df.index if df is not None else None
        return pd.Series([False] * (len(df) if df is not None else 0), index=index)

    sid_series = df[sid_column].apply(normalize_sid)
    target_raw = normalize_sid(sid_value)

    mask = sid_series == target_raw
    if mask.any():
        return mask

    target_num = sid_numeric_key(target_raw)
    if target_num is not None:
        sid_digits_stripped = sid_series.str.replace(r'^0+', '', regex=True).replace('', '0')
        numeric_mask = sid_digits_stripped == target_num
        if numeric_mask.any():
            return numeric_mask

    return mask


def select_by_sid(df, sid_value, sid_column='SIS User ID'):
    """Return rows matching sid_value by shared SID matching rules."""
    if df is None or sid_column not in df.columns:
        return pd.DataFrame()
    return df.loc[sid_match_mask(df, sid_value, sid_column)]
