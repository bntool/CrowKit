"""SDK 数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterator, Mapping, Optional, Tuple

from .parsing import (
    as_float,
    as_int,
    as_optional_text,
    as_text,
    parse_datetime,
    parse_number_list,
    parse_number_spec,
)

_WEEKDAY_NAMES = ("", "一", "二", "三", "四", "五", "六", "日")
_SEMESTER_NAMES = {"0": "第一学期", "1": "第二学期"}


@dataclass(frozen=True)
class Batch:
    """一个选课批次。"""

    xn: str
    xqm: str
    pcid: str
    name: str = ""
    sequence: Optional[int] = None
    start_text: Optional[str] = None
    end_text: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> "Batch":
        return cls(
            xn=as_text(data.get("xn")),
            xqm=as_text(data.get("xqm")),
            pcid=as_text(data.get("pcid")),
            name=as_text(data.get("pcmc")),
            sequence=as_int(data.get("pcxl")),
            start_text=as_optional_text(data.get("qssj")),
            end_text=as_optional_text(data.get("jssj")),
            raw=dict(data),
        )

    @property
    def start_at(self) -> Optional[datetime]:
        return parse_datetime(self.start_text)

    @property
    def end_at(self) -> Optional[datetime]:
        return parse_datetime(self.end_text)

    def is_active(self, now: Optional[datetime] = None) -> bool:
        """当前时间是否处于该批次的选课时间段内。"""
        now = now or datetime.now()
        start, end = self.start_at, self.end_at
        if start is None and end is None:
            return False
        if start is not None and now < start:
            return False
        if end is not None and now > end:
            return False
        return True

    @property
    def semester_name(self) -> str:
        """学期名称。接口约定：xqm=0 第一学期，xqm=1 第二学期。"""
        return _SEMESTER_NAMES.get(self.xqm, f"第{self.xqm}学期")

    @property
    def term_label(self) -> str:
        return f"{self.xn}学年{self.semester_name}"

    @property
    def label(self) -> str:
        return self.name or self.term_label

    def __str__(self) -> str:
        return f"{self.label}（pcid={self.pcid}）"


@dataclass(frozen=True)
class FavoriteSummary:
    """``sc_sclb`` 返回的收藏班级摘要（sckcxq）。"""

    plan_id: str
    teacher: str = ""
    schedule_text: str = ""
    class_code: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, plan_id: str, data: Mapping[str, Any]) -> "FavoriteSummary":
        return cls(
            plan_id=plan_id,
            teacher=as_text(data.get("jsxm")),
            schedule_text=as_text(data.get("cdmc")),
            class_code=as_text(data.get("skbjdm")),
            raw=dict(data),
        )

    @classmethod
    def from_class(cls, plan_id: str, class_section: "ClassSection") -> "FavoriteSummary":
        return cls(
            plan_id=plan_id,
            teacher=class_section.teacher,
            schedule_text=class_section.schedule_text,
            class_code=class_section.class_code,
        )


@dataclass(frozen=True)
class Course:
    """选课列表中的一门课程（对应 ``jhkc`` 的一项）。"""

    code: str
    name: str
    plan_id: str
    course_id: str = ""
    credits: float = 0.0
    hours: float = 0.0
    english_name: str = ""
    attribute_code: str = ""
    attribute_name: str = ""
    nature_code: str = ""
    category_code: str = ""
    category_name: str = ""
    department_code: str = ""
    department_name: str = ""
    college_code: str = ""
    college_name: str = ""
    assessment_code: str = ""
    campus_code: str = ""
    capacity: Optional[int] = None
    favorite: Optional[FavoriteSummary] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(
        cls,
        data: Mapping[str, Any],
        *,
        capacity: Optional[int] = None,
        favorite: Optional[FavoriteSummary] = None,
    ) -> "Course":
        return cls(
            code=as_text(data.get("kcdm")),
            name=as_text(data.get("kcmc")),
            plan_id=as_text(data.get("jxjhid")),
            course_id=as_text(data.get("kcid")),
            credits=as_float(data.get("zxf")),
            hours=as_float(data.get("zxs")),
            english_name=as_text(data.get("kcywmc")),
            attribute_code=as_text(data.get("kcsx")),
            attribute_name=as_text(data.get("kcsxmc")),
            nature_code=as_text(data.get("kcxz")),
            category_code=as_text(data.get("kclbm")),
            category_name=as_text(data.get("kclbmc")),
            department_code=as_text(data.get("kkdwm")),
            department_name=as_text(data.get("kkdwmc")),
            college_code=as_text(data.get("yxsm")),
            college_name=as_text(data.get("yxsmc")),
            assessment_code=as_text(data.get("khfs")),
            campus_code=as_text(data.get("xqdm")),
            capacity=capacity,
            favorite=favorite,
            raw=dict(data),
        )

    @property
    def required(self) -> bool:
        """课程属性是否为必修（kcsx=1）。"""
        return self.attribute_code == "1"

    @property
    def is_favorite(self) -> bool:
        return self.favorite is not None

    def __str__(self) -> str:
        return f"{self.name}（{self.code}，jxjhid={self.plan_id}）"


@dataclass(frozen=True)
class Schedule:
    """一个上课时间地点安排（班级可能有多条）。"""

    description: str = ""
    time_text: str = ""
    week_spec: str = ""
    weekday: Optional[int] = None
    period_spec: str = ""
    weeks: Tuple[int, ...] = ()
    periods: Tuple[int, ...] = ()
    teacher: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> "Schedule":
        weeks = parse_number_list(data.get("zcxl"))
        if not weeks:
            weeks = parse_number_spec(data.get("zc"))
        periods = parse_number_list(data.get("jcxl"))
        if not periods:
            periods = parse_number_spec(data.get("jc"))
        return cls(
            description=as_text(data.get("cdmc")),
            time_text=as_text(data.get("jczw")),
            week_spec=as_text(data.get("zc")),
            weekday=as_int(data.get("zj")),
            period_spec=as_text(data.get("jc")),
            weeks=weeks,
            periods=periods,
            teacher=as_text(data.get("jsxm")),
            raw=dict(data),
        )

    @property
    def weekday_name(self) -> str:
        if self.weekday is None or not 1 <= self.weekday <= 7:
            return ""
        return f"周{_WEEKDAY_NAMES[self.weekday]}"

    def __str__(self) -> str:
        return self.time_text or self.description


@dataclass(frozen=True)
class ClassSection:
    """课程下的一个班级（教学班）。

    接口的 ``kclist`` 可能把同一个班级的多个上课安排拆成多行返回，
    SDK 会按 ``pkid`` 合并为一个 ``ClassSection``，用 ``schedules`` 保存所有安排。
    """

    pkid: str
    plan_id: str = ""
    task_id: str = ""
    course_code: str = ""
    course_name: str = ""
    class_code: str = ""
    class_number: str = ""
    class_name: str = ""
    mode: str = ""
    credits: float = 0.0
    category_code: str = ""
    category_name: str = ""
    attribute_name: str = ""
    teachers: Tuple[str, ...] = ()
    schedules: Tuple[Schedule, ...] = ()
    capacity: Optional[int] = None
    is_favorite: bool = False
    favorite_order: Optional[int] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def teacher(self) -> str:
        return "、".join(self.teachers)

    @property
    def schedule_text(self) -> str:
        seen = []
        for schedule in self.schedules:
            text = schedule.time_text or schedule.description
            if text and text not in seen:
                seen.append(text)
        return "；".join(seen)

    def __str__(self) -> str:
        suffix = f" {self.teacher}" if self.teacher else ""
        return f"{self.class_code or self.class_number}{suffix}"


@dataclass(frozen=True)
class Favorite:
    """一条收藏记录。

    正常情况下 ``class_section`` 一定存在，可以通过 ``pkid`` 直接取消收藏或排序；
    如果接口摘要与班级列表暂时不一致，``class_section`` 可能为 None。
    """

    course: Course
    summary: FavoriteSummary
    class_section: Optional[ClassSection] = None
    order: Optional[int] = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def pkid(self) -> Optional[str]:
        return self.class_section.pkid if self.class_section is not None else None

    @property
    def teacher(self) -> str:
        if self.class_section is not None and self.class_section.teacher:
            return self.class_section.teacher
        return self.summary.teacher

    @property
    def schedule_text(self) -> str:
        if self.class_section is not None and self.class_section.schedule_text:
            return self.class_section.schedule_text
        return self.summary.schedule_text

    @property
    def class_code(self) -> str:
        if self.class_section is not None and self.class_section.class_code:
            return self.class_section.class_code
        return self.summary.class_code

    def __str__(self) -> str:
        order = f"#{self.order} " if self.order is not None else ""
        return f"{order}{self.course.name} {self.class_code} {self.teacher}".strip()


@dataclass(frozen=True)
class ActionResult:
    """收藏、取消收藏、排序接口的返回结果。"""

    success: bool
    message: str = ""
    code: Optional[int] = None
    time: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> "ActionResult":
        success = data.get("success")
        return cls(
            success=success in (1, "1", True),
            message=as_text(data.get("message")),
            code=as_int(data.get("code")),
            time=as_text(data.get("time")),
            raw=dict(data),
        )


@dataclass(frozen=True)
class StudentProfile:
    """``hqxszy`` 返回的学生专业信息。

    其中 ``major_id``（接口字段 ``njzyid``）是 ``kcapmx`` 课程安排接口
    必需的参数。
    """

    grade: str = ""
    education_level_code: str = ""
    major_id: str = ""
    college_code: str = ""
    campus_code: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> "StudentProfile":
        return cls(
            grade=as_text(data.get("nj")),
            education_level_code=as_text(data.get("pyccm")),
            major_id=as_text(data.get("njzyid")),
            college_code=as_text(data.get("yxsm")),
            campus_code=as_text(data.get("xqdm")),
            raw=dict(data),
        )

    @property
    def nj(self) -> str:
        return self.grade

    @property
    def pyccm(self) -> str:
        return self.education_level_code

    @property
    def njzyid(self) -> str:
        return self.major_id

    @property
    def yxsm(self) -> str:
        return self.college_code

    @property
    def xqdm(self) -> str:
        return self.campus_code

    def __str__(self) -> str:
        return f"年级 {self.grade}，专业 {self.major_id}"


@dataclass(frozen=True)
class ClassArrangement:
    """``kcapmx`` 返回的一个班级及其全部上课安排。"""

    class_code: str
    class_number: str = ""
    course_code: str = ""
    course_name: str = ""
    teachers: Tuple[str, ...] = ()
    mode: str = ""
    capacity: Optional[int] = None
    planned: Optional[int] = None
    selected: Optional[int] = None
    remaining: Optional[int] = None
    selection_text: str = ""
    schedules: Tuple[Schedule, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def teacher(self) -> str:
        return "、".join(self.teachers)

    @property
    def schedule_text(self) -> str:
        seen = []
        for schedule in self.schedules:
            text = schedule.time_text or schedule.description
            if text and text not in seen:
                seen.append(text)
        return "；".join(seen)

    @property
    def meeting_count(self) -> int:
        return len(self.schedules)

    def __str__(self) -> str:
        suffix = f" {self.teacher}" if self.teacher else ""
        return f"{self.class_code or self.class_number}{suffix}"


@dataclass(frozen=True)
class CourseArrangement:
    """``kcapmx`` 返回的一门课程及其全部班级。"""

    code: str
    name: str
    display_name: str = ""
    credits: float = 0.0
    hours: float = 0.0
    category_code: str = ""
    category_name: str = ""
    department: str = ""
    department_detail: str = ""
    classes: Tuple[ClassArrangement, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def class_count(self) -> int:
        return len(self.classes)

    @property
    def schedule_count(self) -> int:
        return sum(len(item.schedules) for item in self.classes)

    @property
    def teachers(self) -> Tuple[str, ...]:
        seen = []
        for item in self.classes:
            for teacher in item.teachers:
                if teacher and teacher not in seen:
                    seen.append(teacher)
        return tuple(seen)

    def __str__(self) -> str:
        return self.display_name or f"{self.name}[{self.code}]"


@dataclass(frozen=True)
class CourseArrangementResult:
    """``kcapmx`` 的整体返回结果，可直接迭代其中的课程。"""

    courses: Tuple[CourseArrangement, ...] = ()
    total: int = 0
    semester: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __iter__(self) -> Iterator[CourseArrangement]:
        return iter(self.courses)

    def __len__(self) -> int:
        return len(self.courses)

    def __getitem__(self, index: Any) -> Any:
        return self.courses[index]

    @property
    def total_courses(self) -> int:
        return len(self.courses)

    @property
    def total_classes(self) -> int:
        return sum(len(course.classes) for course in self.courses)

    @property
    def total_schedules(self) -> int:
        return sum(course.schedule_count for course in self.courses)

    def __str__(self) -> str:
        return (
            f"{self.semester or '课程安排'}："
            f"{self.total_courses} 门课程，{self.total_classes} 个班级"
        )
