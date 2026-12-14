"""教务抢课插件:按账号同步教务系统收藏课程。

除首次/失效时用浏览器获取 Cookie 外, 课程列表与收藏操作全部通过 jiaowu_sdk
的 HTTP 接口完成。

task 配置由主程序 API 注入:
- "courses": 读取当前学生专业的全部课程与班级 → courses/account_<key>.json
- "sync": 按传入的选课列表读/删/增/排序收藏
- 缺省: 手动启动占位, 不执行操作
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PLUGIN_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))

from _sdk.sdk import (  # noqa: E402
    PluginContext, find, find_strict, make_driver,
)
from app.core import course_cache  # noqa: E402
from app.core.config_store import decrypt_secret, fernet_protect  # noqa: E402
from app.core.paths import PLUGIN_DATA_DIR  # noqa: E402
from jiaowu_sdk import (  # noqa: E402
    JiaowuAuthenticationError, JiaowuClient, JiaowuError,
)
from selenium.common.exceptions import WebDriverException  # noqa: E402
from selenium.webdriver.common.by import By  # noqa: E402
from selenium.webdriver.common.keys import Keys  # noqa: E402

BATCH_URL = "https://ss.bnu.edu.cn/www/dd/vue/spa/pkk#/batch"
JIAOWU_HOST = "ss.bnu.edu.cn"
COOKIES_FILE = PLUGIN_DATA_DIR / "course-grab" / "cookies.json"
CAS_ERROR_MARKERS = (
    "用户名或密码错误",
    "账号或密码错误",
    "密码错误",
    "用户不存在",
)

COURSE_TASK_STEPS = [
    {"key": "login", "label": "获取登录 Cookie"},
    {"key": "query", "label": "读取课程列表"},
    {"key": "save", "label": "保存课程缓存"},
]
SYNC_STEPS = [
    {"key": "config", "label": "读取收藏配置"},
    {"key": "login", "label": "获取登录 Cookie"},
    {"key": "batch", "label": "读取选课批次"},
    {"key": "read", "label": "读取现有收藏"},
    {"key": "remove", "label": "删除未选收藏"},
    {"key": "add", "label": "添加新收藏"},
    {"key": "sort", "label": "调整收藏顺序"},
    {"key": "verify", "label": "校验收藏顺序"},
]


def _save_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    os.replace(tmp, path)


def _account_key(ctx) -> str:
    account = ctx.cfg("account", {})
    if not isinstance(account, dict):
        account = {}
    value = account.get("id") or account.get("username") or "default"
    return str(value).strip() or "default"


def _account_username(ctx) -> str:
    account = ctx.cfg("account", {})
    return str((account or {}).get("username") or "").strip()


def _load_cookie_entries() -> dict:
    try:
        data = json.loads(COOKIES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    entries = data.get("accounts") if isinstance(data, dict) else None
    return entries if isinstance(entries, dict) else {}


def _cached_cookie(ctx) -> str:
    entry = _load_cookie_entries().get(_account_key(ctx))
    if not isinstance(entry, dict):
        return ""
    token = entry.get("cookie")
    if not token:
        return ""
    try:
        return decrypt_secret(str(token))
    except Exception:
        return ""


def _save_cookie(ctx, cookie: str) -> None:
    entries = _load_cookie_entries()
    entries[_account_key(ctx)] = {
        "cookie": fernet_protect(cookie),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "username": _account_username(ctx),
    }
    _save_json_atomic(COOKIES_FILE, {"accounts": entries})


def _login_new_course(ctx, browser, url: str) -> None:
    try:
        browser.get(url)
    except WebDriverException:
        pass

    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            current = browser.current_url
        except WebDriverException:
            current = ""
        if "cas.bnu.edu.cn" in current:
            break
        if "ss.bnu.edu.cn" in current:
            return
        time.sleep(0.2)
    else:
        try:
            current = browser.current_url
        except WebDriverException:
            current = ""
        if "cas.bnu.edu.cn" not in current:
            return

    ctx.log("正在登录统一身份认证…")
    user = find(
        browser,
        '//input[contains(@placeholder,"学工号") '
        'or contains(@placeholder,"学号") '
        'or contains(@placeholder,"用户名")]',
        timeout=15,
    )
    password = find(
        browser,
        '//input[@type="password" and contains(@placeholder,"密码")]',
        timeout=10,
    )
    if user is None or password is None:
        raise RuntimeError("统一身份认证页面未找到账号或密码输入框")
    user.clear()
    user.send_keys(ctx.username)
    password.clear()
    password.send_keys(ctx.password)

    clicked = False
    for element in browser.find_elements(
            By.XPATH,
            '//a[contains(@class,"login-btn") and '
            'normalize-space(.)="登录"]'):
        try:
            if element.is_displayed():
                browser.execute_script("arguments[0].click()", element)
                clicked = True
                break
        except WebDriverException:
            continue
    if not clicked:
        password.send_keys(Keys.RETURN)

    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            text = browser.find_element(By.TAG_NAME, "body").text or ""
        except WebDriverException:
            text = ""
        for marker in CAS_ERROR_MARKERS:
            if marker in text:
                raise RuntimeError(f"统一身份认证失败: {marker}")
        try:
            current = browser.current_url
        except WebDriverException:
            current = ""
        if "cas.bnu.edu.cn" not in current and "ss.bnu.edu.cn" in current:
            return
        time.sleep(0.3)
    raise RuntimeError("统一身份认证登录超时")


def _browser_cookie_header(browser) -> str:
    cookies = browser.get_cookies()
    names = {str(cookie.get("name") or "") for cookie in cookies}
    if not {"dd.CookieId", "dd.SessionId"} <= names:
        try:
            payload = browser.execute_cdp_cmd("Network.getAllCookies", {})
            all_cookies = payload.get("cookies") or []
        except Exception:
            all_cookies = []
        extra = [
            cookie for cookie in all_cookies
            if "bnu.edu.cn" in str(cookie.get("domain") or "")
        ]
        cookies = extra + cookies

    def _rank(cookie: dict) -> int:
        domain = str(cookie.get("domain") or "")
        return 0 if "ss.bnu.edu.cn" in domain else 1

    pairs = []
    seen = set()
    for cookie in sorted(cookies, key=_rank):
        name = str(cookie.get("name") or "").strip()
        value = cookie.get("value")
        if not name or value is None or name in seen:
            continue
        seen.add(name)
        pairs.append(f"{name}={value}")
    if not {"dd.CookieId", "dd.SessionId"} <= seen:
        raise RuntimeError(
            "未能从浏览器获取教务系统登录 Cookie，请确认登录成功")
    return "; ".join(pairs)


def _open_client(ctx):
    cookie = _cached_cookie(ctx)
    if cookie:
        client = JiaowuClient(host=JIAOWU_HOST, cookie=cookie)
        try:
            client.list_batches()
            ctx.log("使用已缓存的登录 Cookie")
            return client
        except JiaowuAuthenticationError:
            ctx.log("登录 Cookie 已失效，重新登录")
            client.close()

    ctx.log("正在登录并获取 Cookie…")
    browser = make_driver(ctx, headless=True, page_load_strategy="eager")
    try:
        _login_new_course(ctx, browser, BATCH_URL)
        time.sleep(0.5)
        cookie = _browser_cookie_header(browser)
    finally:
        try:
            browser.quit()
        except Exception:
            pass
    _save_cookie(ctx, cookie)
    return JiaowuClient(host=JIAOWU_HOST, cookie=cookie)


def _term(ctx) -> tuple[str, str]:
    return course_cache.normalize_term(
        ctx.cfg("academic_year", "2026"),
        ctx.cfg("semester", "1"),
    )


def _select_batch(ctx, client):
    year, semester = _term(ctx)
    batches = client.list_batches()
    if not batches:
        raise RuntimeError("当前账号没有可选课批次")
    filtered = [
        batch for batch in batches
        if batch.xn == year and batch.xqm == semester
    ]
    pool = filtered or batches
    active = [batch for batch in pool if batch.is_active()]
    chosen = max(
        active or pool,
        key=lambda batch: (
            batch.start_at or datetime.min,
            batch.sequence or 0,
            batch.xn,
            batch.xqm,
            batch.pcid,
        ),
    )
    if not filtered:
        ctx.log(
            f"未找到 {year} 学年 {semester} 学期批次，使用当前批次")
    ctx.log(f"选课批次: {chosen.label}")
    return chosen


def _clean_location(value) -> str:
    text = str(value or "").strip()
    for _ in range(3):
        text = re.sub(
            r"\s*\[\s*[^\]]*\s*\]\s*$", "", text).strip()
        text = re.sub(
            r"\s*[\(（]\s*\d+\s*[\)）]\s*$", "", text).strip()
    return text


_WEEKDAY_BLOCK_RE = re.compile(
    r"(?:周|星期)?[一二三四五六日天](?=\s*[\[\(（]?\s*\d)")


def _schedule_week_spec(schedule) -> str:
    """保留单双周标记: 教务 zc 字段只有 1-16, 单/双在 jczw/skdd 文本中。"""
    week_spec = str(schedule.week_spec or "").strip()
    raw_time = str(schedule.time_text or "").strip()
    if raw_time:
        match = _WEEKDAY_BLOCK_RE.search(raw_time)
        if match:
            text = raw_time[:match.start()].strip()
            text = re.sub(r"\s*周\s*$", "", text).strip()
            if re.search(r"\d", text):
                return text
        if not re.search(r"[单双]", week_spec):
            parity = re.search(r"([单双])\s*周", raw_time)
            if parity:
                return f"{week_spec}{parity.group(1)}"
    return week_spec


def _compact_schedule(schedule) -> list:
    week_spec = _schedule_week_spec(schedule)
    period_spec = str(schedule.period_spec or "").strip()
    periods = tuple(schedule.periods or ())
    raw_time = str(schedule.time_text or "")
    raw_location = str(schedule.description or "")
    if (not periods
            or "不排时间" in raw_time
            or "不排时间" in raw_location):
        return [
            str(schedule.teacher or "").strip(),
            week_spec,
            "none",
        ]

    if not period_spec:
        if len(periods) == 1:
            period_spec = str(periods[0])
        elif periods:
            period_spec = f"{periods[0]}-{periods[-1]}"
    weekday = str(schedule.weekday_name or "").strip()
    time_text = " ".join(
        part for part in (
            week_spec,
            f"{weekday}[{period_spec}节]" if weekday and period_spec else "",
        ) if part
    )
    location = _clean_location(raw_location)
    return [
        str(schedule.teacher or "").strip(),
        time_text,
        location,
    ]


def _build_courses(result) -> dict[str, list]:
    courses: dict[str, list] = {}
    for course in result.courses:
        code = str(course.code or "").strip().upper()
        if not code:
            continue
        classes = []
        for section in course.classes:
            class_code = str(
                section.class_code or section.class_number or "").strip()
            if not class_code:
                continue
            remaining = (
                "" if section.remaining is None else str(section.remaining))
            capacity = (
                "" if section.capacity is None else str(section.capacity))
            schedules = []
            seen = set()
            for schedule in section.schedules:
                compact = _compact_schedule(schedule)
                key = tuple(compact)
                if key in seen:
                    continue
                seen.add(key)
                schedules.append(compact)
            classes.append([
                class_code,
                f"{remaining}/{capacity}",
                schedules,
            ])
        credits = f"{course.credits:g}" if course.credits else ""
        courses[code] = [
            str(course.name or code).strip(),
            credits,
            str(course.category_name or "").strip(),
            classes,
        ]
    return courses


def _run_course_fetch(ctx) -> None:
    steps = [dict(step, status="pending") for step in COURSE_TASK_STEPS]
    steps[0]["status"] = "active"
    ctx.progress(stage="courses", steps=steps, overall_percent=5)
    client = None
    try:
        client = _open_client(ctx)
        steps[0]["status"] = "done"
        steps[1]["status"] = "active"
        ctx.progress(stage="courses", steps=steps, overall_percent=30)
        batch = _select_batch(ctx, client)
        ctx.status("正在读取课程列表…")
        result = client.list_course_arrangements(batch)
        courses = _build_courses(result)
        if not courses:
            raise RuntimeError("教务系统未返回课程数据")

        steps[1]["status"] = "done"
        steps[2]["status"] = "active"
        ctx.progress(stage="courses", steps=steps, overall_percent=85)
        year, semester = _term(ctx)
        account_id = _account_key(ctx)
        data = {
            "schema_version": 5,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "account_id": account_id,
            "academic_year": year,
            "semester": semester,
            "term_label": batch.label,
            "courses": courses,
        }
        _save_json_atomic(
            course_cache.account_courses_file(account_id, year, semester),
            data,
        )
        steps[2]["status"] = "done"
        ctx.progress(
            stage="finish", steps=steps, overall_percent=100, eta_s=0)
        total_classes = sum(len(item[3]) for item in courses.values())
        ctx.status(
            f"课程列表已更新: {len(courses)} 门课程，{total_classes} 个班级",
            done=True)
    except Exception:
        for step in steps:
            if step["status"] == "active":
                step["status"] = "error"
        ctx.progress(stage="courses", steps=steps, overall_percent=0)
        raise
    finally:
        if client is not None:
            client.close()


def _class_short(class_num: str, code: str = "") -> str:
    text = str(class_num or "").strip()
    text = re.sub(r"\s*[\(（][^()（）]*[\)）]\s*$", "", text).strip()
    if "-" in text:
        prefix, rest = text.split("-", 1)
        prefix = prefix.strip()
        if (not code
                or prefix.upper() == str(code).strip().upper()
                or re.fullmatch(r"[A-Za-z]{1,10}\d{3,12}", prefix)):
            text = rest.strip()
    return text


def _class_key(value: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"\s*[\(（][^()（）]*[\)）]\s*$", "", text).strip()
    match = re.search(r"(\d+)\s*班\s*$", text)
    if match:
        return str(int(match.group(1)))
    text = re.sub(r"\s*班\s*$", "", text).strip()
    if re.fullmatch(r"\d+", text):
        return str(int(text))
    return text.upper()


def _load_course_cache(ctx) -> dict[str, list]:
    year, semester = _term(ctx)
    data = course_cache.load_account_courses(
        _account_key(ctx), year, semester)
    if not data:
        return {}
    courses = data.get("courses")
    return courses if isinstance(courses, dict) else {}


def _build_favorite_plan(ctx) -> list[dict]:
    cache = _load_course_cache(ctx)
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(code, class_num="", grouped: bool = False) -> None:
        code = str(code or "").strip().upper()
        if not code:
            return
        raw_values: list[str] = []
        if class_num:
            raw_values = [str(class_num)]
        else:
            course = cache.get(code)
            if isinstance(course, list) and len(course) > 3:
                raw_values = [
                    str(row[0])
                    for row in course[3]
                    if isinstance(row, (list, tuple)) and row and row[0]
                ]
            if not raw_values:
                raw_values = [""]
        for raw in raw_values:
            short = _class_short(raw, code)
            key = (code, _class_key(short) if short else "")
            if key in seen:
                continue
            seen.add(key)
            entries.append({
                "code": code,
                "class_num": short,
                "class_code": f"{code}-{short}" if short else "",
                "key": key,
                "grouped": grouped,
            })

    raw_order = ctx.cfg("course_order")
    if isinstance(raw_order, list):
        for item in raw_order:
            if not isinstance(item, dict):
                continue
            code = item.get("code")
            values = []
            if item.get("class_num"):
                values.append(item.get("class_num"))
            if isinstance(item.get("class_nums"), (list, tuple)):
                values.extend(item.get("class_nums"))
            if values:
                for value in values:
                    add(code, value, bool(item.get("grouped")))
            else:
                add(code, "", bool(item.get("grouped")))

    raw_courses = ctx.cfg("courses")
    if isinstance(raw_courses, dict):
        for code, raw_classes in raw_courses.items():
            if isinstance(raw_classes, str):
                values = re.split(r"[,，\s]+", raw_classes)
            elif isinstance(raw_classes, (list, tuple)):
                values = [str(value) for value in raw_classes]
            else:
                values = []
            values = [value.strip() for value in values if value.strip()]
            if values:
                for value in values:
                    add(code, value)
            else:
                add(code, "")

    if not entries:
        return []

    if not cache:
        raise RuntimeError("课程列表尚未缓存，请先刷新课程列表")
    missing = []
    for entry in entries:
        course = cache.get(entry["code"])
        if (not isinstance(course, list) or not course
                or not str(course[0] or "").strip()):
            missing.append(entry["code"])
            continue
        entry["name"] = str(course[0]).strip()
        if entry["class_num"] and len(course) > 3:
            known = {
                _class_key(_class_short(row[0], entry["code"]))
                for row in course[3]
                if isinstance(row, (list, tuple)) and row and row[0]
            }
            if _class_key(entry["class_num"]) not in known:
                ctx.log(
                    f"课程 {entry['code']} 的班级 {entry['class_num']} "
                    "不在本地课程缓存中，仍尝试在教务系统中匹配")
    if missing:
        raise RuntimeError(
            "以下课程不在本地课程缓存中，请刷新课程列表: "
            + ", ".join(sorted(set(missing))))
    if any(not entry.get("class_num") for entry in entries):
        raise RuntimeError("存在没有班级的课程配置，无法同步收藏")
    return entries


def _favorite_pkids(ctx, client, batch, desired: list[dict]) -> list[str]:
    if not desired:
        return []

    courses = client.list_courses(batch)
    by_code = {}
    for course in courses:
        code = str(course.code or "").strip().upper()
        if code and code not in by_code:
            by_code[code] = course

    groups: dict[str, list[dict]] = {}
    for entry in desired:
        groups.setdefault(entry["code"], []).append(entry)

    missing = []
    for code, entries in groups.items():
        course = by_code.get(code)
        if course is None:
            name = entries[0].get("name") or ""
            if name:
                for candidate in client.search_courses(name, batch):
                    if str(candidate.code or "").strip().upper() == code:
                        course = candidate
                        break
        if course is None:
            missing.append(code)
            continue

        ctx.status(f"正在匹配班级: {entries[0].get('name') or code}")
        classes = client.list_classes(
            course, batch, with_favorite_order=False)
        by_class_code = {
            str(section.class_code or "").strip().upper(): section
            for section in classes
        }
        by_class_number = {}
        for section in classes:
            number = str(section.class_number or "").strip()
            by_class_number.setdefault(number.lstrip("0") or "0", section)

        for entry in entries:
            full_code = str(entry.get("class_code") or "").strip().upper()
            section = by_class_code.get(full_code)
            if section is None:
                number = str(entry.get("class_num") or "").strip()
                section = by_class_number.get(number.lstrip("0") or "0")
            if section is None:
                missing.append(f"{code} 班级 {entry.get('class_num')}")
                continue
            entry["pkid"] = section.pkid

    if missing:
        raise RuntimeError(
            "以下课程/班级未在教务系统中找到: "
            + "、".join(sorted(set(missing))))
    ctx.log(f"已匹配 {len(desired)} 个班级到教务系统 pkid")
    return [entry["pkid"] for entry in desired]


def _sync_favorites_http(ctx, client, batch, desired: list[dict],
                         steps: list[dict]) -> None:
    desired_pkids = [entry["pkid"] for entry in desired]

    steps[3]["status"] = "active"
    ctx.progress(stage="favorites", steps=steps, overall_percent=45)
    ctx.status("正在读取现有收藏…")
    current = client.list_favorites(batch, enrich=False)
    if any(not favorite.pkid for favorite in current):
        raise RuntimeError("部分收藏记录缺少 pkid，无法安全同步")
    current_pkids = [
        favorite.pkid for favorite in current if favorite.pkid]
    ctx.log(f"现有收藏 {len(current_pkids)} 个")
    steps[3]["status"] = "done"

    current_set = set(current_pkids)
    desired_set = set(desired_pkids)
    to_remove = [
        pkid for pkid in current_pkids if pkid not in desired_set]
    to_add = [
        pkid for pkid in desired_pkids if pkid not in current_set]

    steps[4]["status"] = "active"
    ctx.progress(stage="favorites", steps=steps, overall_percent=55)
    if to_remove:
        ctx.status(f"正在取消 {len(to_remove)} 个未选收藏…")
        result = client.remove_favorites(to_remove, batch)
        if not result.success:
            raise RuntimeError(result.message or "取消收藏失败")
        ctx.log(f"已取消收藏 {len(to_remove)} 个班级")
    steps[4]["status"] = "done"

    steps[5]["status"] = "active"
    ctx.progress(stage="favorites", steps=steps, overall_percent=65)
    if to_add:
        ctx.status(f"正在收藏 {len(to_add)} 个新增班级…")
        result = client.add_favorites(to_add, batch)
        if not result.success:
            raise RuntimeError(result.message or "添加收藏失败")
        ctx.log(f"已新增收藏 {len(to_add)} 个班级")
    steps[5]["status"] = "done"

    steps[6]["status"] = "active"
    ctx.progress(stage="favorites", steps=steps, overall_percent=80)
    if desired_pkids:
        ctx.status("正在提交收藏顺序…")
        result = client.reorder_favorites(desired_pkids, batch)
        if not result.success:
            raise RuntimeError(result.message or "收藏排序失败")
        ctx.log(f"已提交 {len(desired_pkids)} 个班级的收藏顺序")
    steps[6]["status"] = "done"

    steps[7]["status"] = "active"
    ctx.progress(stage="favorites", steps=steps, overall_percent=90)
    final = client.list_favorites(batch, enrich=False)
    final_pkids = [
        favorite.pkid for favorite in final if favorite.pkid]
    if desired_pkids and final_pkids != desired_pkids:
        ctx.log("首次顺序校验未通过，重新提交一次排序")
        client.reorder_favorites(desired_pkids, batch)
        final = client.list_favorites(batch, enrich=False)
        final_pkids = [
            favorite.pkid for favorite in final if favorite.pkid]
    if final_pkids != desired_pkids:
        actual = " -> ".join(final_pkids)
        expected = " -> ".join(desired_pkids)
        raise RuntimeError(
            f"收藏顺序校验失败; 期望: {expected}; 实际: {actual}")
    ctx.log("收藏顺序校验通过")
    steps[7]["status"] = "done"


def _run_sync(ctx) -> None:
    steps = [dict(step, status="pending") for step in SYNC_STEPS]
    steps[0]["status"] = "done"
    steps[1]["status"] = "active"
    ctx.progress(stage="favorites", steps=steps, overall_percent=5)
    client = None
    try:
        desired = _build_favorite_plan(ctx)
        client = _open_client(ctx)
        steps[1]["status"] = "done"

        steps[2]["status"] = "active"
        ctx.progress(stage="favorites", steps=steps, overall_percent=20)
        ctx.status("正在读取选课批次与班级信息…")
        batch = _select_batch(ctx, client)
        _favorite_pkids(ctx, client, batch, desired)
        steps[2]["status"] = "done"

        _sync_favorites_http(ctx, client, batch, desired, steps)
        ctx.progress(stage="favorites", steps=steps, overall_percent=100)
        ctx.status(
            f"收藏课程同步完成: 共 {len(desired)} 个班级，顺序已校验",
            done=True)
    except Exception:
        for step in steps:
            if step["status"] == "active":
                step["status"] = "error"
        ctx.progress(stage="favorites", steps=steps, overall_percent=0)
        raise
    finally:
        if client is not None:
            client.close()


def main() -> None:
    ctx = PluginContext()
    task = str(ctx.cfg("task") or "").strip()
    if task == "courses":
        _run_course_fetch(ctx)
        return
    if task == "sync":
        _run_sync(ctx)
        return


if __name__ == "__main__":
    main()
