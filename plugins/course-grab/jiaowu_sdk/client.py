"""教务选课系统 Python SDK 客户端。"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from urllib.parse import urlsplit

import requests

from .exceptions import (
    JiaowuAPIError,
    JiaowuAuthenticationError,
    JiaowuBatchError,
    JiaowuHTTPError,
    JiaowuResponseError,
    JiaowuValidationError,
)
from .models import (
    ActionResult,
    Batch,
    ClassArrangement,
    ClassSection,
    Course,
    CourseArrangement,
    CourseArrangementResult,
    Favorite,
    FavoriteSummary,
    Schedule,
    StudentProfile,
)
from .parsing import (
    as_float,
    as_int,
    as_text,
    join_unique,
    normalize_cookie,
    parse_number_spec,
)

BATCHES_PATH = "/www/zy/xsxk/xsxk_pclb"
COURSES_PATH = "/www/zy/xsxk/sc_sclb"
CLASSES_PATH = "/www/zy/xsxk/xk_xklist_xq"
FAVORITE_PATH = "/www/zy/xsxk/sc_sckc"
FAVORITE_LIST_PATH = "/www/zy/xsxk/sc_sclist"
REORDER_PATH = "/www/zy/xsxk/sc_yxjsz"
STUDENT_PROFILE_PATH = "/www/zy/xsxk/hqxszy"
COURSE_ARRANGEMENTS_PATH = "/www/zy/kbbp/kcapmx"

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
)

BatchLike = Union[
    Batch,
    Mapping[str, Any],
    str,
    Sequence[str],
    None,
]


def _normalize_host(host: str) -> Tuple[str, str]:
    """返回 ``(origin, netloc)``，接受带或不带协议的输入。"""
    text = as_text(host).strip().rstrip("/")
    if not text:
        raise JiaowuValidationError("host 不能为空")
    parsed = urlsplit(text if "://" in text else "//" + text)
    scheme = (parsed.scheme or "https").lower()
    if scheme not in ("http", "https"):
        raise JiaowuValidationError("host 只支持 http 或 https")
    netloc = parsed.netloc
    if not netloc:
        raise JiaowuValidationError(f"无法解析 host：{host!r}")
    if any(ch.isspace() for ch in netloc):
        raise JiaowuValidationError(f"host 中包含空白字符：{host!r}")
    return f"{scheme}://{netloc}", netloc


def _pkid_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        return as_text(value.get("pkid")).strip()
    pkid = getattr(value, "pkid", None)
    return as_text(pkid).strip()


def _plan_id_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        return as_text(value.get("jxjhid") or value.get("plan_id")).strip()
    plan_id = getattr(value, "plan_id", None)
    return as_text(plan_id).strip()


def _major_id_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        return as_text(value.get("njzyid") or value.get("major_id")).strip()
    major_id = getattr(value, "major_id", None)
    if major_id is None:
        major_id = getattr(value, "njzyid", None)
    return as_text(major_id).strip()


def _strip_course_code_suffix(name: str, code: str) -> str:
    """``kcapmx`` 的 kcmc 形如 ``理论力学A[PHY11001]``，去掉末尾代码。"""
    if code:
        marker = f"[{code}]"
        if name.endswith(marker):
            return name[: -len(marker)].rstrip()
    return name


def _capacity_from_entry(entry: Any) -> Optional[int]:
    if isinstance(entry, Mapping):
        for key in ("kxrs", "xxrs", "pkrs", "xkrssx"):
            value = as_int(entry.get(key))
            if value is not None:
                return value
        return None
    return as_int(entry)


class JiaowuClient:
    """教务选课系统客户端。

    一个客户端对应一个用户的 Cookie。构造后可以：

    - :meth:`list_batches` / :meth:`current_batch` 查看选课批次
    - :meth:`list_courses` 查看课程
    - :meth:`list_classes` 查看课程下的班级
    - :meth:`get_student_profile` / :meth:`get_njzyid` 获取学生专业信息
    - :meth:`list_course_arrangements` 获取课程安排明细（kcapmx）
    - :meth:`list_favorites` 查看收藏
    - :meth:`add_favorite` / :meth:`remove_favorite` 收藏或取消收藏
    - :meth:`reorder_favorites` / :meth:`move_favorite` 调整收藏顺序
    """

    def __init__(
        self,
        host: str,
        cookie: str,
        *,
        timeout: float = 20.0,
        session: Optional[requests.Session] = None,
        verify: bool = True,
        user_agent: Optional[str] = None,
        extra_headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        self._origin, self.host = _normalize_host(host)
        self._cookie = normalize_cookie(cookie)
        self.timeout = timeout
        self.verify = verify
        self._session = session or requests.Session()
        self._headers = self._build_headers(user_agent)
        if extra_headers:
            self._headers.update({str(k): str(v) for k, v in extra_headers.items()})

    def _build_headers(self, user_agent: Optional[str]) -> Dict[str, str]:
        headers = {
            "Accept": "*/*",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7,en-US;q=0.6",
            "Cookie": self._cookie,
            "Origin": self._origin,
            "Referer": f"{self._origin}/www/dd/vue/spa/pkk",
            "User-Agent": user_agent or DEFAULT_USER_AGENT,
            "X-Requested-With": "XMLHttpRequest",
            "sec-ch-ua": '"Microsoft Edge";v="159", "Not/A)Brand";v="8", "Chromium";v="159"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }
        return headers

    # ------------------------------------------------------------------
    # 构造与配置
    # ------------------------------------------------------------------
    @classmethod
    def from_env(
        cls,
        host_var: str = "JIAOWU_HOST",
        cookie_var: str = "JIAOWU_COOKIE",
        **kwargs: Any,
    ) -> "JiaowuClient":
        """从环境变量读取 host 和 cookie。"""
        host = os.environ.get(host_var, "")
        cookie = os.environ.get(cookie_var, "")
        if not host or not cookie:
            raise JiaowuValidationError(f"环境变量 {host_var} / {cookie_var} 未设置")
        return cls(host=host, cookie=cookie, **kwargs)

    @property
    def origin(self) -> str:
        return self._origin

    @property
    def cookie(self) -> str:
        return self._cookie

    @cookie.setter
    def cookie(self, value: str) -> None:
        self.set_cookie(value)

    def set_cookie(self, cookie: str) -> None:
        """更新 Cookie，适用于长时间运行的程序中刷新登录态。"""
        self._cookie = normalize_cookie(cookie)
        self._headers["Cookie"] = self._cookie

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> "JiaowuClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"JiaowuClient(host={self.host!r})"

    # ------------------------------------------------------------------
    # 底层请求
    # ------------------------------------------------------------------
    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        data: Optional[Mapping[str, Any]] = None,
        params: Optional[Mapping[str, Any]] = None,
        check: bool = True,
    ) -> Dict[str, Any]:
        """请求任意相对路径接口，返回解析后的 JSON 字典。

        该方法是给文档之外的新接口预留的扩展入口。
        """
        method = method.upper()
        if method not in ("GET", "POST"):
            raise JiaowuValidationError("只支持 GET 或 POST 请求")
        if not isinstance(path, str) or not path.startswith("/"):
            raise JiaowuValidationError("path 必须是以 / 开头的相对路径")
        if method == "GET" and data is not None:
            raise JiaowuValidationError("GET 请求不能携带 data，请使用 params")
        return self._request(method, path, data=data, params=params, check=check)

    def _request(
        self,
        method: str,
        path: str,
        *,
        data: Optional[Mapping[str, Any]] = None,
        params: Optional[Mapping[str, Any]] = None,
        check: bool = True,
    ) -> Dict[str, Any]:
        url = self._origin + path
        headers = dict(self._headers)
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"

        try:
            response = self._session.request(
                method,
                url,
                headers=headers,
                data=data,
                params=params,
                timeout=self.timeout,
                verify=self.verify,
            )
        except requests.RequestException as exc:
            raise JiaowuHTTPError(f"网络请求失败：{exc}", url=url) from exc

        status = response.status_code
        if not getattr(response, "encoding", None):
            # 部分接口只返回 application/json，不带 charset；中文按 UTF-8 解码。
            response.encoding = "utf-8"
        body = response.text or ""
        if status in (401, 403):
            raise JiaowuAuthenticationError(
                f"Cookie 可能已失效或没有访问权限（HTTP {status}）",
                url=url,
                body=body,
            )
        if status >= 400:
            raise JiaowuHTTPError(
                f"请求失败（HTTP {status}）",
                url=url,
                status_code=status,
                body=body,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            lowered = body.lower()
            if "<html" in lowered or "<!doctype html" in lowered or "登录" in body:
                raise JiaowuAuthenticationError(
                    "服务器返回了登录页面，Cookie 可能已失效或过期",
                    url=url,
                    body=body,
                ) from exc
            raise JiaowuResponseError(
                "服务器返回的内容不是 JSON，可能登录态失效或接口有误",
                url=url,
                body=body,
            ) from exc

        if not isinstance(payload, dict):
            raise JiaowuResponseError("接口返回的 JSON 顶层不是对象", url=url, body=body)

        if check:
            self._validate_payload(payload, url=url, body=body)
        return payload

    @staticmethod
    def _validate_payload(payload: Mapping[str, Any], *, url: str, body: str) -> None:
        success = payload.get("success")
        error = payload.get("error")
        code = payload.get("code")

        failed = False
        if success is not None and success not in (1, "1", True):
            failed = True
        if error is not None and error not in (0, "0", False):
            failed = True
        if code is not None and code not in (200, "200"):
            failed = True
        if not failed:
            return

        message = as_text(payload.get("message")) or "接口返回失败"
        if any(word in message for word in ("登录", "认证", "未授权", "权限")):
            raise JiaowuAuthenticationError(message, url=url, body=body)
        raise JiaowuAPIError(
            f"接口调用失败：{message}",
            code=as_int(code),
            payload=payload,
            url=url,
        )

    def _get(self, path: str) -> Dict[str, Any]:
        return self._request("GET", path)

    def _post(self, path: str, data: Mapping[str, Any]) -> Dict[str, Any]:
        return self._request("POST", path, data=data)

    # ------------------------------------------------------------------
    # 批次
    # ------------------------------------------------------------------
    def list_batches(self) -> List[Batch]:
        """获取学生选课批次列表。"""
        payload = self._get(BATCHES_PATH)
        data = payload.get("data") or []
        if not isinstance(data, list):
            raise JiaowuResponseError("xsxk_pclb 接口的 data 不是列表")
        return [Batch.from_api(item) for item in data if isinstance(item, Mapping)]

    get_batches = list_batches

    def current_batch(self, *, now: Optional[datetime] = None) -> Batch:
        """返回当前正在进行的批次；都不在进行中时返回开始时间最晚的批次。"""
        batches = self.list_batches()
        if not batches:
            raise JiaowuBatchError("当前账号没有可选课批次")

        active = [batch for batch in batches if batch.is_active(now)]
        candidates = active or batches
        return max(candidates, key=self._batch_sort_key)

    get_current_batch = current_batch

    @staticmethod
    def _batch_sort_key(batch: Batch) -> Tuple[datetime, int, str, str, str]:
        return (
            batch.start_at or datetime.min,
            batch.sequence or 0,
            batch.xn,
            batch.xqm,
            batch.pcid,
        )

    def resolve_batch(self, batch: BatchLike = None) -> Batch:
        """把多种批次写法统一转换为 :class:`Batch`。

        支持：

        - ``None``：自动选择当前批次
        - :class:`Batch` 对象
        - ``pcid`` 字符串
        - 含 ``pcid``、``xn``、``xqm`` 的字典
        - ``(xn, xqm, pcid)`` 三元组
        """
        if isinstance(batch, Batch):
            self._check_batch(batch)
            return batch
        if batch is None:
            return self.current_batch()

        if isinstance(batch, Mapping):
            resolved = Batch(
                xn=as_text(batch.get("xn")),
                xqm=as_text(batch.get("xqm")),
                pcid=as_text(batch.get("pcid") or batch.get("id")),
                name=as_text(batch.get("pcmc") or batch.get("name")),
                sequence=as_int(batch.get("pcxl") or batch.get("sequence")),
                start_text=batch.get("qssj") or batch.get("start_text"),
                end_text=batch.get("jssj") or batch.get("end_text"),
                raw=dict(batch),
            )
            self._check_batch(resolved)
            return resolved

        if isinstance(batch, str):
            pcid = batch.strip()
            if not pcid:
                raise JiaowuBatchError("pcid 不能为空")
            for item in self.list_batches():
                if item.pcid == pcid:
                    return item
            raise JiaowuBatchError(f"找不到 pcid 为 {pcid!r} 的选课批次")

        if isinstance(batch, Sequence) and not isinstance(batch, (str, bytes)):
            if len(batch) != 3:
                raise JiaowuBatchError("批次三元组格式应为 (xn, xqm, pcid)")
            resolved = Batch(xn=as_text(batch[0]), xqm=as_text(batch[1]), pcid=as_text(batch[2]))
            self._check_batch(resolved)
            return resolved

        raise JiaowuBatchError(f"无法识别的批次参数：{batch!r}")

    @staticmethod
    def _check_batch(batch: Batch) -> None:
        if not batch.pcid or not batch.xn or not batch.xqm:
            raise JiaowuBatchError("批次必须包含 pcid、xn、xqm 三个字段")

    def _batch_payload(self, batch: BatchLike = None) -> Tuple[Batch, Dict[str, str]]:
        resolved = self.resolve_batch(batch)
        return resolved, {"pcid": resolved.pcid, "xn": resolved.xn, "xqm": resolved.xqm}

    def _resolve_term(
        self,
        xn: Any = None,
        xqm: Any = None,
        *,
        batch: BatchLike = None,
    ) -> Tuple[str, str]:
        """返回 ``(xn, xqm)``。xqm 约定：0 第一学期，1 第二学期。"""
        if batch is not None:
            resolved = self.resolve_batch(batch)
            if xn is None:
                xn = resolved.xn
            if xqm is None:
                xqm = resolved.xqm
        elif xn is None or xqm is None:
            resolved = self.current_batch()
            if xn is None:
                xn = resolved.xn
            if xqm is None:
                xqm = resolved.xqm

        xn_text = as_text(xn).strip()
        xqm_text = as_text(xqm).strip()
        if not xn_text or not xqm_text:
            raise JiaowuValidationError("xn 和 xqm 不能为空")
        return xn_text, xqm_text

    # ------------------------------------------------------------------
    # 课程安排明细（kcapmx）
    # ------------------------------------------------------------------
    def get_student_profile(
        self,
        xn: Any = None,
        xqm: Any = None,
        *,
        batch: BatchLike = None,
    ) -> StudentProfile:
        """获取学生专业信息，其中 ``major_id``/``njzyid`` 用于课程安排接口。

        不传 ``xn``/``xqm`` 时使用当前选课批次；也可直接传 ``batch``。
        """
        xn_text, xqm_text = self._resolve_term(xn, xqm, batch=batch)
        payload = self._post(
            STUDENT_PROFILE_PATH,
            {"xn": xn_text, "xqm": xqm_text},
        )
        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise JiaowuResponseError("hqxszy 接口未返回学生专业信息")
        profile = StudentProfile.from_api(data)
        if not profile.major_id:
            raise JiaowuResponseError("hqxszy 接口返回的数据缺少 njzyid")
        return profile

    def get_njzyid(
        self,
        xn: Any = None,
        xqm: Any = None,
        *,
        batch: BatchLike = None,
    ) -> str:
        """只获取 ``njzyid`` 的快捷方法。"""
        return self.get_student_profile(xn, xqm, batch=batch).major_id

    def list_course_arrangements(
        self,
        njzyid: Any = None,
        xn: Any = None,
        xqm: Any = None,
        *,
        batch: BatchLike = None,
        params: Optional[Mapping[str, Any]] = None,
    ) -> CourseArrangementResult:
        """获取某专业在某学期的全部课程安排明细。

        实现会 POST ``/www/zy/kbbp/kcapmx``。不传 ``njzyid`` 时自动调用
        ``hqxszy`` 获取当前学生的专业 id；不传 ``xn``/``xqm`` 时使用当前
        选课批次。

        ``params`` 会作为额外表单参数原样提交（例如 ``{"kcmc": "理论力学"}``
        可作为服务端课程名筛选）。
        """
        xn_text, xqm_text = self._resolve_term(xn, xqm, batch=batch)
        major_id = _major_id_text(njzyid)
        if not major_id:
            major_id = self.get_student_profile(xn_text, xqm_text).major_id

        if params is not None and not isinstance(params, Mapping):
            raise JiaowuValidationError("params 必须是字典")
        form: Dict[str, Any] = dict(params or {})
        form.update({"njzyid": major_id, "xn": xn_text, "xqm": xqm_text})

        payload = self._post(COURSE_ARRANGEMENTS_PATH, form)
        data = payload.get("data") or {}
        if not isinstance(data, Mapping):
            raise JiaowuResponseError("kcapmx 接口的 data 格式不正确")
        rows = data.get("jslist") or []
        if not isinstance(rows, list):
            raise JiaowuResponseError("kcapmx 接口的 jslist 不是列表")

        courses = self._build_course_arrangements(rows)
        total = as_int(data.get("zts"))
        return CourseArrangementResult(
            courses=tuple(courses),
            total=total if total is not None else len(rows),
            semester=as_text(data.get("xnxq")),
            raw=dict(data),
        )

    get_course_arrangements = list_course_arrangements

    @staticmethod
    def _build_course_arrangements(rows: Iterable[Mapping[str, Any]]) -> List[CourseArrangement]:
        course_groups: Dict[str, List[Mapping[str, Any]]] = {}
        course_order: List[str] = []
        for index, row in enumerate(rows):
            key = as_text(row.get("kcdm")).strip()
            if not key:
                key = as_text(row.get("kcmc")).strip() or f"__course_{index}"
            if key not in course_groups:
                course_groups[key] = []
                course_order.append(key)
            course_groups[key].append(row)

        courses: List[CourseArrangement] = []
        for course_key in course_order:
            course_rows = course_groups[course_key]
            first = course_rows[0]
            code = as_text(first.get("kcdm")).strip()
            display_name = as_text(first.get("kcmc")).strip()
            name = _strip_course_code_suffix(display_name, code) or display_name or code

            class_groups: Dict[str, List[Mapping[str, Any]]] = {}
            class_order: List[str] = []
            for index, row in enumerate(course_rows):
                class_key = as_text(row.get("skbjdm")).strip()
                if not class_key:
                    class_key = as_text(row.get("uuid")).strip() or f"__class_{index}"
                if class_key not in class_groups:
                    class_groups[class_key] = []
                    class_order.append(class_key)
                class_groups[class_key].append(row)

            classes: List[ClassArrangement] = []
            for class_key in class_order:
                class_rows = class_groups[class_key]
                class_first = class_rows[0]
                teachers = join_unique(
                    as_text(row.get("jsxm")) for row in class_rows
                )
                schedules: List[Schedule] = []
                seen_schedules = set()
                for row in class_rows:
                    week_spec = as_text(row.get("zc")).strip()
                    period_spec = as_text(row.get("jcxl")).strip()
                    schedule = Schedule(
                        description=as_text(row.get("cdmc")).strip()
                        or as_text(row.get("skdd")).strip(),
                        time_text=as_text(row.get("skdd")).strip()
                        or as_text(row.get("jc")).strip(),
                        week_spec=week_spec,
                        weekday=as_int(row.get("zj")),
                        period_spec=period_spec,
                        weeks=parse_number_spec(week_spec),
                        periods=parse_number_spec(period_spec),
                        teacher=as_text(row.get("jsxm")).strip(),
                        raw=dict(row),
                    )
                    schedule_key = (
                        schedule.week_spec,
                        schedule.weekday,
                        schedule.period_spec,
                        schedule.weeks,
                        schedule.periods,
                        schedule.time_text,
                        schedule.teacher,
                    )
                    if schedule_key in seen_schedules:
                        continue
                    seen_schedules.add(schedule_key)
                    schedules.append(schedule)

                schedules.sort(
                    key=lambda item: (
                        item.weekday if item.weekday is not None else 99,
                        item.periods[0] if item.periods else 99,
                        item.weeks[0] if item.weeks else 999,
                        item.teacher,
                    )
                )
                classes.append(
                    ClassArrangement(
                        class_code=as_text(class_first.get("skbjdm")).strip(),
                        class_number=as_text(class_first.get("skbh")).strip(),
                        course_code=code,
                        course_name=name,
                        teachers=teachers,
                        mode=as_text(class_first.get("skfs")).strip(),
                        capacity=as_int(class_first.get("xkrssx")),
                        planned=as_int(class_first.get("pkrs")),
                        selected=as_int(class_first.get("xks")),
                        remaining=as_int(class_first.get("syrs")),
                        selection_text=as_text(class_first.get("xkmtrs")).strip(),
                        schedules=tuple(schedules),
                        raw=class_first,
                    )
                )

            classes.sort(
                key=lambda item: (
                    as_int(item.class_number)
                    if item.class_number and as_int(item.class_number) is not None
                    else 9999,
                    item.class_code,
                )
            )
            courses.append(
                CourseArrangement(
                    code=code,
                    name=name,
                    display_name=display_name,
                    credits=as_float(first.get("xf")),
                    hours=as_float(first.get("zxs")),
                    category_code=as_text(first.get("kclbm")).strip(),
                    category_name=as_text(first.get("kclbmc")).strip(),
                    department=as_text(first.get("kkdw")).strip(),
                    department_detail=as_text(first.get("dwjc")).strip(),
                    classes=tuple(classes),
                    raw=first,
                )
            )
        return courses

    # ------------------------------------------------------------------
    # 课程与班级
    # ------------------------------------------------------------------
    def list_courses(self, batch: BatchLike = None) -> List[Course]:
        """列出指定批次（默认当前批次）下的所有课程。"""
        resolved = self.resolve_batch(batch)
        payload = self._post(
            COURSES_PATH,
            {
                "pcid": resolved.pcid,
                "zfx": "1",
                "xn": resolved.xn,
                "xqm": resolved.xqm,
            },
        )
        data = payload.get("data") or {}
        if isinstance(data, list):
            rows = data
            capacities: Mapping[str, Any] = {}
            favorites: Mapping[str, Any] = {}
        elif isinstance(data, Mapping):
            rows = data.get("jhkc") or []
            capacities = data.get("kxrs") or {}
            favorites = data.get("sckcxq") or {}
        else:
            raise JiaowuResponseError("sc_sclb 接口的 data 格式不正确")

        if not isinstance(rows, list):
            raise JiaowuResponseError("sc_sclb 接口的 jhkc 不是列表")
        if not isinstance(capacities, Mapping):
            capacities = {}
        if not isinstance(favorites, Mapping):
            favorites = {}

        courses = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            plan_id = as_text(row.get("jxjhid"))
            capacity = _capacity_from_entry(capacities.get(plan_id))
            favorite_data = favorites.get(plan_id)
            favorite = None
            if isinstance(favorite_data, Mapping):
                favorite = FavoriteSummary.from_api(plan_id, favorite_data)
            courses.append(Course.from_api(row, capacity=capacity, favorite=favorite))
        return courses

    get_courses = list_courses

    def search_courses(self, keyword: str, batch: BatchLike = None) -> List[Course]:
        """按课程名称、课程代码、英文名或 jxjhid 模糊搜索课程。"""
        text = as_text(keyword).strip().casefold()
        if not text:
            return self.list_courses(batch)
        result = []
        for course in self.list_courses(batch):
            haystack = " ".join(
                [
                    course.name,
                    course.code,
                    course.english_name,
                    course.plan_id,
                    course.course_id,
                ]
            ).casefold()
            if text in haystack:
                result.append(course)
        return result

    find_courses = search_courses

    def _fetch_classes(
        self, plan_id: str, batch: BatchLike = None
    ) -> Tuple[List[Mapping[str, Any]], List[str], Mapping[str, Any]]:
        _, batch_data = self._batch_payload(batch)
        payload = self._post(
            CLASSES_PATH,
            {
                **batch_data,
                "zfx": "1",
                "xkjd": "7",
                "jxjhid": plan_id,
            },
        )
        data = payload.get("data") or {}
        if not isinstance(data, Mapping):
            raise JiaowuResponseError("xk_xklist_xq 接口的 data 格式不正确")
        rows = data.get("kclist") or []
        if not isinstance(rows, list):
            raise JiaowuResponseError("xk_xklist_xq 接口的 kclist 不是列表")
        favorite_pkids = [
            str(item) for item in (data.get("sckc") or []) if item is not None and str(item).strip()
        ]
        capacities = data.get("kxrs_dict") or {}
        if not isinstance(capacities, Mapping):
            capacities = {}
        return [row for row in rows if isinstance(row, Mapping)], favorite_pkids, capacities

    def list_classes(
        self,
        course: Any,
        batch: BatchLike = None,
        *,
        with_favorite_order: bool = True,
    ) -> List[ClassSection]:
        """列出课程下的班级。

        ``course`` 可以是 :class:`Course`、:class:`ClassSection`、课程
        ``jxjhid`` 字符串，或包含 ``jxjhid`` 的字典。

        ``with_favorite_order=True``（默认）会额外读取一次收藏列表，用
        服务端真实的 ``yxj`` 填充 ``favorite_order``；批量浏览大量课程时
        可以设为 ``False`` 减少请求，此时 ``favorite_order`` 为 ``None``。
        """
        plan_id = _plan_id_text(course)
        if not plan_id:
            raise JiaowuValidationError("course 必须包含 jxjhid/plan_id")
        resolved = self.resolve_batch(batch)
        rows, favorite_pkids, capacities = self._fetch_classes(plan_id, resolved)
        order_map: Optional[Dict[str, int]] = None
        if with_favorite_order:
            _, yxj_dict, _ = self._fetch_favorite_rows(resolved)
            order_map = {}
            for pkid, value in yxj_dict.items():
                key = as_text(pkid).strip()
                order = as_int(value)
                if key and order is not None:
                    order_map[key] = order
            favorite_pkids = list(dict.fromkeys([*favorite_pkids, *order_map.keys()]))
        return self._build_classes(rows, favorite_pkids, capacities, order_map)

    get_classes = list_classes

    @staticmethod
    def _build_classes(
        rows: Iterable[Mapping[str, Any]],
        favorite_pkids: Iterable[str],
        capacities: Mapping[str, Any],
        favorite_orders: Optional[Mapping[str, int]] = None,
    ) -> List[ClassSection]:
        favorite_set = {
            str(pkid) for pkid in favorite_pkids if str(pkid).strip()
        }
        order_map = dict(favorite_orders or {})

        groups: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            pkid = as_text(row.get("pkid")).strip()
            if not pkid:
                # 正常数据都带 pkid；缺失时退化为 jxrwid，保证不丢班级。
                pkid = as_text(row.get("jxrwid")).strip()
            if not pkid:
                continue

            group = groups.get(pkid)
            if group is None:
                group = {"rows": [], "teachers": [], "schedules": []}
                groups[pkid] = group
            group["rows"].append(row)

            teacher = as_text(row.get("jsxm")).strip()
            if teacher:
                group["teachers"].append(teacher)

            schedule = Schedule.from_api(row)
            schedule_key = (
                schedule.description,
                schedule.time_text,
                schedule.week_spec,
                schedule.weekday,
                schedule.period_spec,
                schedule.weeks,
                schedule.periods,
            )
            if schedule_key not in group["schedules"]:
                group["schedules"].append(schedule)

        result = []
        for pkid, group in groups.items():
            rows_in_group = group["rows"]
            first = rows_in_group[0]
            schedules = sorted(
                group["schedules"],
                key=lambda item: (
                    item.weekday if item.weekday is not None else 99,
                    item.periods[0] if item.periods else 99,
                    item.description,
                ),
            )
            result.append(
                ClassSection(
                    pkid=pkid,
                    plan_id=as_text(first.get("jxjhid")),
                    task_id=as_text(first.get("jxrwid")),
                    course_code=as_text(first.get("kcdm")),
                    course_name=as_text(first.get("kcmc")),
                    class_code=as_text(first.get("skbjdm")),
                    class_number=as_text(first.get("skbh")),
                    class_name=as_text(first.get("skbjmc")),
                    mode=as_text(first.get("skfsmc")),
                    credits=as_float(first.get("zxf")),
                    category_code=as_text(first.get("kclbm")),
                    category_name=as_text(first.get("kclbmc")),
                    attribute_name=as_text(first.get("kcsxmc")),
                    teachers=join_unique(group["teachers"]),
                    schedules=tuple(schedules),
                    capacity=_capacity_from_entry(capacities.get(pkid)),
                    is_favorite=pkid in favorite_set,
                    favorite_order=order_map.get(pkid),
                    raw=first,
                )
            )
        return result

    # ------------------------------------------------------------------
    # 收藏
    # ------------------------------------------------------------------
    def _fetch_favorite_rows(
        self, batch: BatchLike = None
    ) -> Tuple[List[Mapping[str, Any]], Mapping[str, Any], Mapping[str, Any]]:
        """读取网页“收藏结果”页使用的收藏列表接口。

        ``yxj_dict``（收藏顺序）和收藏班级列表。它比逐个课程查询
        ``sckc`` 更准确，也少很多请求。
        """
        _, batch_data = self._batch_payload(batch)
        payload = self._post(
            FAVORITE_LIST_PATH,
            {
                **batch_data,
                "zfx": "1",
            },
        )
        data = payload.get("data") or {}
        if not isinstance(data, Mapping):
            raise JiaowuResponseError("sc_sclist 接口的 data 格式不正确")
        rows = data.get("jhkc") or []
        if not isinstance(rows, list):
            raise JiaowuResponseError("sc_sclist 接口的 jhkc 不是列表")
        order_map = data.get("yxj_dict") or {}
        capacities = data.get("kxrs") or {}
        if not isinstance(order_map, Mapping):
            order_map = {}
        if not isinstance(capacities, Mapping):
            capacities = {}
        return [row for row in rows if isinstance(row, Mapping)], order_map, capacities

    @staticmethod
    def _favorite_summary(plan_id: str, row: Mapping[str, Any]) -> FavoriteSummary:
        schedule_text = " ".join(
            part for part in (as_text(row.get("jczw")), as_text(row.get("cdmc"))) if part
        )
        return FavoriteSummary(
            plan_id=plan_id,
            teacher=as_text(row.get("jsxm")),
            schedule_text=schedule_text,
            class_code=as_text(row.get("skbjdm")),
            raw=dict(row),
        )

    def list_favorites(
        self, batch: BatchLike = None, *, enrich: bool = True
    ) -> List[Favorite]:
        """列出当前批次下已收藏的班级，并带上收藏顺序。

        收藏顺序来自网页收藏页使用的 ``sc_sclist`` 接口中的
        ``yxj_dict``，与网页上看到的顺序一致。

        ``enrich=True``（默认）会再请求收藏班级所属课程的班级列表，
        补全班级的全部上课时间；``enrich=False`` 只使用收藏接口返回的
        代表时间，速度更快。
        """
        resolved = self.resolve_batch(batch)
        rows, yxj_dict, capacities = self._fetch_favorite_rows(resolved)
        if not rows:
            return []

        rows_by_pkid: Dict[str, List[Mapping[str, Any]]] = {}
        row_order: List[str] = []
        for row in rows:
            pkid = as_text(row.get("pkid")).strip()
            if not pkid:
                continue
            if pkid not in rows_by_pkid:
                rows_by_pkid[pkid] = []
                row_order.append(pkid)
            rows_by_pkid[pkid].append(row)

        order_map: Dict[str, int] = {}
        for pkid, value in yxj_dict.items():
            key = as_text(pkid).strip()
            order = as_int(value)
            if key and order is not None:
                order_map[key] = order

        ordered_pkids = [
            pkid
            for pkid, _ in sorted(order_map.items(), key=lambda item: (item[1], item[0]))
            if pkid in rows_by_pkid
        ]
        ordered_pkids.extend(pkid for pkid in row_order if pkid not in order_map)

        base_classes = {
            item.pkid: item
            for item in self._build_classes(rows, ordered_pkids, capacities)
        }
        favorites: List[Favorite] = []
        for pkid in ordered_pkids:
            first = rows_by_pkid[pkid][0]
            plan_id = as_text(first.get("jxjhid"))
            order = order_map.get(pkid)
            class_section = base_classes.get(pkid)
            if class_section is not None:
                class_section = replace(
                    class_section,
                    is_favorite=True,
                    favorite_order=order,
                )
            favorites.append(
                Favorite(
                    course=Course.from_api(first),
                    summary=self._favorite_summary(plan_id, first),
                    class_section=class_section,
                    order=order,
                )
            )

        if enrich:
            details: Dict[str, ClassSection] = {}
            plan_ids = list(
                dict.fromkeys(
                    as_text(row.get("jxjhid"))
                    for row in rows
                    if as_text(row.get("jxjhid"))
                )
            )
            for plan_id in plan_ids:
                detail_rows, detail_pkids, detail_capacities = self._fetch_classes(
                    plan_id, resolved
                )
                for item in self._build_classes(detail_rows, detail_pkids, detail_capacities):
                    details.setdefault(item.pkid, item)

            enriched_favorites = []
            for favorite in favorites:
                detail = details.get(favorite.pkid or "")
                if detail is not None:
                    detail = replace(
                        detail,
                        is_favorite=True,
                        favorite_order=favorite.order,
                    )
                    favorite = replace(favorite, class_section=detail)
                enriched_favorites.append(favorite)
            favorites = enriched_favorites

        rank = {pkid: index for index, pkid in enumerate(ordered_pkids)}
        favorites.sort(
            key=lambda item: (
                item.order is None,
                item.order or 0,
                rank.get(item.pkid or "", len(rank)),
                item.course.name,
                item.class_code,
            )
        )
        return favorites

    get_favorites = list_favorites

    def add_favorites(self, pkids: Any, batch: BatchLike = None) -> ActionResult:
        """批量收藏班级。``pkids`` 可以是 pkid 字符串、班级对象或可迭代对象。"""
        return self._change_favorites(pkids, action=1, batch=batch)

    def add_favorite(self, pkid: Any, batch: BatchLike = None) -> ActionResult:
        """收藏一个班级。"""
        return self.add_favorites(pkid, batch=batch)

    def remove_favorites(self, pkids: Any, batch: BatchLike = None) -> ActionResult:
        """批量取消收藏班级。"""
        return self._change_favorites(pkids, action=2, batch=batch)

    def remove_favorite(self, pkid: Any, batch: BatchLike = None) -> ActionResult:
        """取消收藏一个班级。"""
        return self.remove_favorites(pkid, batch=batch)

    def _change_favorites(self, pkids: Any, *, action: int, batch: BatchLike = None) -> ActionResult:
        normalized = self._normalize_pkids(pkids)
        _, batch_data = self._batch_payload(batch)
        payload = self._post(
            FAVORITE_PATH,
            {
                "pksc": json.dumps(normalized, ensure_ascii=False, separators=(",", ":")),
                "type": str(action),
                "xn": batch_data["xn"],
                "xqm": batch_data["xqm"],
            },
        )
        return ActionResult.from_api(payload)

    @staticmethod
    def _normalize_pkids(pkids: Any) -> List[str]:
        if isinstance(pkids, (str, bytes)) or isinstance(pkids, Mapping) or hasattr(pkids, "pkid"):
            items = [pkids]
        else:
            try:
                items = list(pkids)
            except TypeError as exc:
                raise JiaowuValidationError("pkids 必须是 pkid 或可迭代对象") from exc

        result = []
        seen = set()
        for item in items:
            pkid = _pkid_text(item)
            if not pkid:
                raise JiaowuValidationError(f"无效的 pkid：{item!r}")
            if pkid in seen:
                continue
            seen.add(pkid)
            result.append(pkid)
        if not result:
            raise JiaowuValidationError("pkids 不能为空")
        return result

    def reorder_favorites(self, pkids: Any, batch: BatchLike = None) -> ActionResult:
        """按给定顺序重新排列收藏。

        ``pkids`` 的顺序就是收藏顺序，序号从 1 开始。通常应传入
        :meth:`list_favorites` 返回的全部 pkid；只是想移动一个班级时，
        用 :meth:`move_favorite` 更方便。
        """
        normalized = self._normalize_pkids(pkids)
        _, batch_data = self._batch_payload(batch)
        pksz = [{"pkid": pkid, "yxj": index} for index, pkid in enumerate(normalized, start=1)]
        payload = self._post(
            REORDER_PATH,
            {
                "pksz": json.dumps(pksz, ensure_ascii=False, separators=(",", ":")),
                "xn": batch_data["xn"],
                "xqm": batch_data["xqm"],
            },
        )
        return ActionResult.from_api(payload)

    set_favorite_order = reorder_favorites

    def move_favorite(self, pkid: Any, position: int, batch: BatchLike = None) -> ActionResult:
        """把一个收藏班级移动到指定位置（从 1 开始），自动提交完整顺序。"""
        pkid_text = _pkid_text(pkid)
        if not pkid_text:
            raise JiaowuValidationError("pkid 不能为空")
        if isinstance(position, bool) or not isinstance(position, int):
            raise JiaowuValidationError("position 必须是整数")
        if position < 1:
            raise JiaowuValidationError("position 必须从 1 开始")

        favorites = self.list_favorites(batch, enrich=False)
        missing = [item for item in favorites if item.pkid is None]
        if missing:
            raise JiaowuResponseError(
                "部分收藏记录缺少 pkid，无法安全地整体排序；请先检查收藏列表，或直接调用 reorder_favorites"
            )
        ordered = [item.pkid for item in favorites if item.pkid]
        if pkid_text not in ordered:
            raise JiaowuValidationError(f"班级 {pkid_text!r} 不在收藏列表中")
        if position > len(ordered):
            raise JiaowuValidationError(
                f"position 超出范围：收藏共 {len(ordered)} 项，不能移动到第 {position} 位"
            )

        ordered.remove(pkid_text)
        ordered.insert(position - 1, pkid_text)
        return self.reorder_favorites(ordered, batch=batch)
