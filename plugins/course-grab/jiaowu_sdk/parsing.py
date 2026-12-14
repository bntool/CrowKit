"""低层解析与类型转换工具。"""

from __future__ import annotations

import re
import urllib.parse
from datetime import datetime
from typing import Any, Iterable, Optional, Tuple

_DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d",
)


def as_text(value: Any, default: str = "") -> str:
    """把接口中的值安全地转换为字符串。"""
    if value is None:
        return default
    if isinstance(value, str):
        return value
    return str(value)


def as_optional_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def as_int(value: Any) -> Optional[int]:
    """把 ``"90"``、``90.0`` 等值转换为 int，无法转换时返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None


def as_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_datetime(value: Any) -> Optional[datetime]:
    """解析教务系统常见的日期时间字符串。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _numbers_from_csv(value: str) -> Tuple[int, ...]:
    result = []
    for part in value.split(","):
        part = part.strip()
        number = as_int(part)
        if number is not None:
            result.append(number)
    return tuple(result)


def parse_number_spec(value: Any) -> Tuple[int, ...]:
    """解析 ``1-16``、``2,5-8``、``3`` 这类周次/节次表达式。

    返回去重并按从小到大排序的整数元组。无法解析的部分会被忽略。
    """
    text = as_text(value).strip()
    if not text:
        return ()

    result = []
    for part in re.split(r"[,，、]", text):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d+)\s*[-~—]\s*(\d+)", part)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if start > end:
                start, end = end, start
            result.extend(range(start, end + 1))
            continue
        number = as_int(part)
        if number is not None:
            result.append(number)

    return tuple(sorted(set(result)))


def parse_number_list(value: Any) -> Tuple[int, ...]:
    """解析接口中已经展开的 ``3,4`` / ``1,2,3`` 列表。"""
    text = as_text(value).strip()
    if not text:
        return ()
    return tuple(sorted(set(_numbers_from_csv(text))))


def join_unique(items: Iterable[str]) -> Tuple[str, ...]:
    """按首次出现顺序去重，忽略空字符串。"""
    result = []
    seen = set()
    for item in items:
        text = as_text(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return tuple(result)


def normalize_cookie(cookie: str) -> str:
    """接受原始 Cookie 字符串或 ``Cookie: ...`` 形式。"""
    text = as_text(cookie).strip()
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    if not text:
        raise ValueError("cookie 不能为空")
    return text


def parse_cookie_pairs(cookie: str) -> dict:
    """把 Cookie 字符串解析成字典（仅用于调试，不用于发送请求）。"""
    result = {}
    for part in normalize_cookie(cookie).split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        result[key.strip()] = urllib.parse.unquote(value.strip())
    return result
