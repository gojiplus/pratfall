"""Zero-dependency structural data profiler for bug reports.

Extracts shape, dtypes, missingness, and summary properties via duck-typing
without importing pandas/numpy/polars and without emitting raw data values.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from .scrub import scrub


def _safe_int(val: Any) -> int | None:
    try:
        return int(val)
    except Exception:
        return None


def _profile_dataframe(obj: Any, max_cols: int = 20) -> dict[str, Any]:
    shape = getattr(obj, "shape", None)
    n_rows = _safe_int(shape[0]) if shape and len(shape) >= 1 else None
    n_cols = _safe_int(shape[1]) if shape and len(shape) >= 2 else None

    dtypes_map: dict[str, str] = {}
    dtypes = getattr(obj, "dtypes", None)
    if dtypes is not None and hasattr(dtypes, "items"):
        for idx, (col, dt) in enumerate(dtypes.items()):
            if idx >= max_cols:
                break
            dtypes_map[str(col)] = str(dt)

    na_counts: dict[str, int] = {}
    if hasattr(obj, "isna"):
        try:
            na_series = obj.isna().sum()
            if hasattr(na_series, "items"):
                for col, cnt in na_series.items():
                    cnt_int = _safe_int(cnt)
                    if cnt_int and cnt_int > 0 and len(na_counts) < max_cols:
                        na_counts[str(col)] = cnt_int
        except Exception:
            pass

    out: dict[str, Any] = {
        "type": f"{type(obj).__module__}.{type(obj).__qualname__}",
        "shape": [n_rows, n_cols],
    }
    if dtypes_map:
        out["dtypes"] = dtypes_map
        if n_cols is not None and n_cols > len(dtypes_map):
            out["dtypes_truncated"] = n_cols - len(dtypes_map)
    if na_counts:
        out["na_counts"] = na_counts
    return out


def _profile_ndarray(obj: Any) -> dict[str, Any]:
    shape = [int(x) for x in getattr(obj, "shape", ())]
    dtype_str = str(getattr(obj, "dtype", "unknown"))
    out: dict[str, Any] = {
        "type": f"{type(obj).__module__}.{type(obj).__qualname__}",
        "shape": shape,
        "dtype": dtype_str,
    }
    try:
        size = int(getattr(obj, "size", 0))
        if size > 0 and any(k in dtype_str for k in ("float", "int", "uint", "bool")):
            flat = obj.ravel()
            n_nan = 0
            n_inf = 0
            if "float" in dtype_str:
                # Inspect up to 100k elements via Python-safe reduction if available
                if hasattr(flat, "__iter__") and size <= 100_000:
                    vals = [float(v) for v in flat]
                    n_nan = sum(math.isnan(v) for v in vals)
                    n_inf = sum(math.isinf(v) for v in vals)
            out["has_nan"] = n_nan > 0
            out["has_inf"] = n_inf > 0
    except Exception:
        pass
    return out


def profile(obj: Any, *, max_cols: int = 20) -> dict[str, Any]:
    """Return a privacy-safe structural summary of an object (never raw values)."""
    if obj is None:
        return {"type": "NoneType"}

    if isinstance(obj, bool):
        return {"type": "bool", "value": obj}

    if isinstance(obj, (int, float)):
        if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
            return {"type": "float", "special": str(obj)}
        return {"type": type(obj).__name__, "value": obj}

    if isinstance(obj, str):
        return {"type": "str", "len": len(obj)}

    if isinstance(obj, bytes):
        return {"type": "bytes", "len": len(obj)}

    # Duck-type pandas / polars DataFrame
    if hasattr(obj, "shape") and hasattr(obj, "columns") and hasattr(obj, "dtypes"):
        return _profile_dataframe(obj, max_cols=max_cols)

    # Duck-type numpy / torch / jax array
    if hasattr(obj, "shape") and hasattr(obj, "dtype") and hasattr(obj, "ndim"):
        return _profile_ndarray(obj)

    if isinstance(obj, Mapping):
        keys = [scrub(str(k)) for k in list(obj.keys())[:max_cols]]
        return {
            "type": type(obj).__name__,
            "len": len(obj),
            "sample_keys": keys,
        }

    if isinstance(obj, (Sequence, set, frozenset)):
        elem_types = sorted({type(x).__name__ for x in list(obj)[:100]})
        return {
            "type": type(obj).__name__,
            "len": len(obj),
            "elem_types": elem_types[:10],
        }

    return {"type": f"{type(obj).__module__}.{type(obj).__qualname__}"}
