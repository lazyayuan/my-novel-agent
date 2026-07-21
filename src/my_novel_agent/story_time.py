from __future__ import annotations

import ast
import operator
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple


DAY_PARTS = {
    "early_morning": {"order": 1, "zh": "凌晨"},
    "morning": {"order": 2, "zh": "早上"},
    "noon": {"order": 3, "zh": "中午"},
    "afternoon": {"order": 4, "zh": "下午"},
    "evening": {"order": 5, "zh": "傍晚"},
    "night": {"order": 6, "zh": "夜晚"},
    "late_night": {"order": 7, "zh": "深夜"},
}
PRECISIONS = {"date", "day_part", "minute"}
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLOCK_TIME_RE = re.compile(r"^\d{2}:\d{2}$")

_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def shift_story_date(base_date: str, offset_days: int, day_part: Optional[str] = None) -> Dict[str, Any]:
    base = _parse_iso_date(base_date, "base_date")
    shifted = base + timedelta(days=int(offset_days))
    normalized_day_part = _normalize_day_part(day_part) if day_part else None
    return {
        "calendar_date": shifted.isoformat(),
        "day_part": normalized_day_part,
        "display": _display_date(shifted, normalized_day_part),
    }


def compare_story_time(a: Any, b: Any) -> Dict[str, Any]:
    left = _parse_story_time(a, "a")
    right = _parse_story_time(b, "b")
    left_key = _time_sort_key(left)
    right_key = _time_sort_key(right)
    if left_key < right_key:
        order = "before"
    elif left_key > right_key:
        order = "after"
    else:
        order = "same"
    day_diff = (right["date"] - left["date"]).days
    return {
        "order": order,
        "day_diff": day_diff,
        "same_day": day_diff == 0,
    }


def calculate(expression: str) -> Dict[str, Any]:
    text = str(expression or "").strip()
    if not text:
        raise ValueError("expression is required")
    if len(text) > 200:
        raise ValueError("expression is too long")
    tree = ast.parse(text, mode="eval")
    result = _eval_arithmetic_node(tree)
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return {"result": result}


def validate_timepoint_fields(timepoint: Dict[str, Any], require_calendar_date: bool = False) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    timepoint_id = str(timepoint.get("id") or "<unknown>")

    calendar_date = timepoint.get("calendar_date")
    if calendar_date:
        try:
            _parse_iso_date(str(calendar_date), "calendar_date")
        except ValueError as exc:
            errors.append(f"{timepoint_id} {exc}")
    elif require_calendar_date:
        errors.append(f"{timepoint_id} calendar_date is required for TL-MAIN TimePoint")
    else:
        warnings.append(f"{timepoint_id} missing calendar_date")

    day_part = timepoint.get("day_part")
    if day_part:
        try:
            _normalize_day_part(str(day_part))
        except ValueError as exc:
            errors.append(f"{timepoint_id} {exc}")

    precision = timepoint.get("precision")
    if precision and precision not in PRECISIONS:
        errors.append(f"{timepoint_id} precision must be one of: {', '.join(sorted(PRECISIONS))}")

    clock_time = timepoint.get("clock_time")
    if clock_time:
        try:
            _parse_clock_time(str(clock_time), "clock_time")
        except ValueError as exc:
            errors.append(f"{timepoint_id} {exc}")

    return {"ok": not errors, "errors": errors, "warnings": warnings}


def validate_timeline_order(
    timepoints: Iterable[Dict[str, Any]],
    chapter_id: Optional[str] = None,
    timeline_id: str = "TL-MAIN",
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    selected: List[Dict[str, Any]] = []
    for point in timepoints or []:
        if not isinstance(point, dict):
            errors.append("timepoint must be an object")
            continue
        if str(point.get("timeline_id") or "") != timeline_id:
            validation = validate_timepoint_fields(point, require_calendar_date=False)
            warnings.extend(validation["warnings"])
            errors.extend(validation["errors"])
            continue
        if chapter_id and point.get("chapter_id") != chapter_id:
            continue
        validation = validate_timepoint_fields(point, require_calendar_date=True)
        warnings.extend(validation["warnings"])
        errors.extend(validation["errors"])
        if validation["ok"]:
            selected.append(point)

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for point in selected:
        grouped.setdefault(str(point.get("chapter_id") or ""), []).append(point)

    for points in grouped.values():
        points.sort(key=lambda item: (item.get("local_order") is None, item.get("local_order") or 0, str(item.get("id") or "")))
        previous: Optional[Tuple[Tuple[Any, ...], Dict[str, Any]]] = None
        for point in points:
            key = _timepoint_sort_key(point)
            if previous and key < previous[0]:
                errors.append(
                    f"{point.get('id') or '<unknown>'} moves backwards before "
                    f"{previous[1].get('id') or '<unknown>'}"
                )
            previous = (key, point)

    return {"ok": not errors, "errors": errors, "warnings": warnings}


def _eval_arithmetic_node(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_arithmetic_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp):
        op = _BINARY_OPERATORS.get(type(node.op))
        if op is None:
            raise ValueError("unsupported arithmetic operator")
        left = _eval_arithmetic_node(node.left)
        right = _eval_arithmetic_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("exponent is too large")
        return op(left, right)
    if isinstance(node, ast.UnaryOp):
        op = _UNARY_OPERATORS.get(type(node.op))
        if op is None:
            raise ValueError("unsupported unary operator")
        return op(_eval_arithmetic_node(node.operand))
    raise ValueError("only safe arithmetic expressions are allowed")


def _parse_story_time(value: Any, field: str) -> Dict[str, Any]:
    if isinstance(value, dict):
        calendar_date = value.get("calendar_date")
        day_part = value.get("day_part")
        clock_time = value.get("clock_time")
    else:
        parts = str(value or "").strip().split()
        if not parts:
            raise ValueError(f"{field} is required")
        calendar_date = parts[0]
        day_part = parts[1] if len(parts) > 1 else None
        clock_time = parts[2] if len(parts) > 2 else None
    parsed_date = _parse_iso_date(str(calendar_date or ""), f"{field}.calendar_date")
    normalized_day_part = _normalize_day_part(str(day_part)) if day_part else None
    parsed_clock = _parse_clock_time(str(clock_time), f"{field}.clock_time") if clock_time else None
    return {"date": parsed_date, "day_part": normalized_day_part, "clock_minutes": parsed_clock}


def _time_sort_key(value: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        value["date"],
        DAY_PARTS.get(value.get("day_part") or "", {}).get("order", 0),
        value.get("clock_minutes") if value.get("clock_minutes") is not None else -1,
    )


def _timepoint_sort_key(point: Dict[str, Any]) -> Tuple[Any, ...]:
    parsed = _parse_story_time(point, "timepoint")
    return _time_sort_key(parsed)


def _normalize_day_part(day_part: str) -> str:
    normalized = str(day_part or "").strip().lower()
    if normalized not in DAY_PARTS:
        raise ValueError(f"day_part must be one of: {', '.join(DAY_PARTS)}")
    return normalized


def _parse_iso_date(value: str, field: str) -> date:
    text = str(value or "").strip()
    if not ISO_DATE_RE.match(text):
        raise ValueError(f"{field} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid calendar date") from exc


def _parse_clock_time(value: str, field: str) -> int:
    text = str(value or "").strip()
    if not CLOCK_TIME_RE.match(text):
        raise ValueError(f"{field} must be HH:MM")
    parsed = datetime.strptime(text, "%H:%M")
    return parsed.hour * 60 + parsed.minute


def _display_date(value: date, day_part: Optional[str]) -> str:
    base = f"{value.year}年{value.month}月{value.day}日"
    if not day_part:
        return base
    return f"{base}{DAY_PARTS[day_part]['zh']}"
