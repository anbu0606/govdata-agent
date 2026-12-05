"""Compare the agent's query result with the ground-truth result.

This is "execution accuracy", the metric used by text-to-SQL benchmarks such
as Spider and BIRD: two SQL queries can be written very differently and still be
correct, so we compare what they RETURN, not the SQL text.

- strict : same number of rows, and every ground-truth column appears (as a
           multiset of values) somewhere in the agent's result. Column names and
           column order are ignored; extra columns in the agent's result are fine.
- relaxed: the key (first) ground-truth column matches, or, for a "top 1"
           question, the agent's first row contains the ground-truth answer.

Numbers match within a small tolerance (rounding differences are not errors).
"""

from typing import Any, Dict, List, Optional, Sequence


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _decimals(x: Any) -> Optional[int]:
    """Decimal places shown in a ground-truth number (3.4 -> 1), None for integers."""
    if isinstance(x, float):
        text = repr(x)
        if "e" not in text and "." in text:
            return len(text.split(".")[1].rstrip("0")) or 0
    return None


def values_equal(a: Any, b: Any) -> bool:
    """a = agent value, b = ground-truth value."""
    if _is_num(a) and _is_num(b):
        tol = max(0.01, 0.0005 * abs(float(b)))
        d = _decimals(b)
        if d is not None and d < 2:
            # Ground truth was rounded (e.g. ROUND(x, 1) = 3.4): accept any agent value
            # that rounds to it (3.4286 or 3.43), not just values within 0.01.
            tol = max(tol, 0.5 * 10 ** (-d) + 1e-9)
        return abs(float(a) - float(b)) <= tol
    if a is None or b is None:
        return a is None and b is None
    return str(a).strip().lower() == str(b).strip().lower()


def _sort_key(v: Any):
    if v is None:
        return (0, 0.0, "")
    if _is_num(v):
        return (1, float(v), "")
    return (2, 0.0, str(v).strip().lower())


def column_values_match(a: Sequence[Any], b: Sequence[Any]) -> bool:
    """Same multiset of values (order ignored, numeric tolerance)."""
    if len(a) != len(b):
        return False
    return all(values_equal(x, y) for x, y in zip(sorted(a, key=_sort_key), sorted(b, key=_sort_key)))


def _columns(result: Dict[str, Any]) -> Dict[str, List[Any]]:
    cols = result.get("columns") or (list(result["rows"][0].keys()) if result.get("rows") else [])
    return {c: [row.get(c) for row in result.get("rows", [])] for c in cols}


def compare_results(predicted: Optional[Dict[str, Any]], truth: Dict[str, Any]) -> Dict[str, bool]:
    """Return {"strict": bool, "relaxed": bool} for one question."""
    if not predicted or predicted.get("rows") is None:
        return {"strict": False, "relaxed": False}

    pred_cols = _columns(predicted)
    true_cols = _columns(truth)
    pred_rows = predicted.get("rows", [])
    true_rows = truth.get("rows", [])

    strict = False
    if len(pred_rows) == len(true_rows):
        unused = list(pred_cols.values())
        strict = True
        for t_vals in true_cols.values():
            match_idx = next((i for i, p in enumerate(unused) if column_values_match(p, t_vals)), None)
            if match_idx is None:
                strict = False
                break
            unused.pop(match_idx)

    relaxed = strict
    if not relaxed and true_cols:
        key_vals = next(iter(true_cols.values()))
        if len(pred_rows) == len(true_rows) and any(column_values_match(p, key_vals) for p in pred_cols.values()):
            relaxed = True
        elif len(true_rows) == 1 and pred_rows:
            # "Top 1" questions: the agent's first row must contain a value of the
            # ground-truth answer row (e.g. it returned the department NAME plus the
            # same budget figure, where the truth returned the department ID).
            answers = [v for v in true_rows[0].values() if v is not None]
            relaxed = any(values_equal(p, t) for p in pred_rows[0].values() for t in answers)
    return {"strict": strict, "relaxed": relaxed}
