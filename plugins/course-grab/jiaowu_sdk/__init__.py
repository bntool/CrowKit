"""jiaowu_sdk - 教务选课系统 Python SDK。

主要入口是 :class:`JiaowuClient`::

    from jiaowu_sdk import JiaowuClient

    client = JiaowuClient(host="example.edu.cn", cookie="dd.CookieId=...")
    favorites = client.list_favorites()
"""

from __future__ import annotations

from .client import JiaowuClient
from .exceptions import (
    JiaowuAPIError,
    JiaowuAuthenticationError,
    JiaowuBatchError,
    JiaowuError,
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
from .parsing import parse_cookie_pairs, parse_number_spec

__version__ = "0.2.0"

__all__ = [
    "JiaowuClient",
    "Batch",
    "Course",
    "ClassSection",
    "Favorite",
    "FavoriteSummary",
    "Schedule",
    "StudentProfile",
    "CourseArrangement",
    "ClassArrangement",
    "CourseArrangementResult",
    "ActionResult",
    "JiaowuError",
    "JiaowuValidationError",
    "JiaowuBatchError",
    "JiaowuHTTPError",
    "JiaowuResponseError",
    "JiaowuAuthenticationError",
    "JiaowuAPIError",
    "parse_cookie_pairs",
    "parse_number_spec",
    "__version__",
]
