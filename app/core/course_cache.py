"""course-grab 专业目录与课程列表的本地缓存读取。

缓存文件由插件子进程(selenium 抓取)写入:
- 专业目录(全局共用一份): 用户数据目录/plugins/course-grab/majors.json
- 各专业课程列表: 用户数据目录/plugins/course-grab/courses/<sha1前16位>.json

本模块只读; 写入逻辑在 plugins/course-grab/plugin.py。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .paths import PLUGIN_DATA_DIR

GRAB_DIR = PLUGIN_DATA_DIR / "course-grab"
CATALOG_FILE = GRAB_DIR / "majors.json"


def normalize_term(year: object, semester: object) -> tuple[str, str]:
    match = re.search(r"(\d{4})", str(year or ""))
    year_text = match.group(1) if match else "2026"
    semester_text = "0" if str(semester) == "0" else "1"
    return year_text, semester_text


def account_course_key(account_id: str, year: object, semester: object) -> str:
    year_text, semester_text = normalize_term(year, semester)
    raw = "|".join((str(account_id), year_text, semester_text))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def account_courses_file(
    account_id: str, year: object, semester: object
) -> Path:
    return (
        GRAB_DIR / "courses"
        / f"account_{account_course_key(account_id, year, semester)}.json"
    )


def load_account_courses(
    account_id: str, year: object, semester: object
) -> dict | None:
    try:
        data = json.loads(
            account_courses_file(account_id, year, semester)
            .read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(
            data.get("courses"), (list, dict)):
        return None
    return data


def course_key(level: str, grade: str, dept: str, major: str) -> str:
    """课程列表缓存文件键: sha1("level|grade|dept|major") 前 16 位。

    注意: 插件侧 plugin.py 有一份相同实现, 修改时两处必须同步。
    """
    raw = "|".join(str(x) for x in (level, grade, dept, major))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def courses_file(level: str, grade: str, dept: str, major: str) -> Path:
    return GRAB_DIR / "courses" / f"{course_key(level, grade, dept, major)}.json"


def load_catalog() -> dict | None:
    """读取专业目录缓存; 文件缺失或损坏返回 None(前端引导用户抓取)。"""
    try:
        data = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("levels"), list):
        return None
    return data


def load_courses(level: str, grade: str, dept: str, major: str) -> dict | None:
    """读取某专业的课程缓存; 兼容旧版列表与新版课程字典。"""
    try:
        data = json.loads(
            courses_file(level, grade, dept, major).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(
            data.get("courses"), (list, dict)):
        return None
    return data
