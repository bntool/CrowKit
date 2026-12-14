"""SDK 异常类型。"""

from __future__ import annotations

from typing import Any, Mapping, Optional


class JiaowuError(Exception):
    """所有 SDK 异常的基类。"""


class JiaowuValidationError(JiaowuError, ValueError):
    """调用参数不合法。"""


class JiaowuBatchError(JiaowuError):
    """选课批次不存在或无法确定。"""


class JiaowuHTTPError(JiaowuError):
    """HTTP 请求失败。"""

    def __init__(self, message: str, *, url: str = "", status_code: Optional[int] = None, body: str = ""):
        super().__init__(message)
        self.url = url
        self.status_code = status_code
        self.body = body


class JiaowuResponseError(JiaowuError):
    """服务器返回的内容不是预期的 JSON 结构。"""

    def __init__(self, message: str, *, url: str = "", body: str = ""):
        super().__init__(message)
        self.url = url
        self.body = body


class JiaowuAuthenticationError(JiaowuResponseError):
    """Cookie 失效、未登录或没有访问权限。"""


class JiaowuAPIError(JiaowuError):
    """接口返回 success=0 或 error/code 表示失败。"""

    def __init__(
        self,
        message: str,
        *,
        code: Optional[int] = None,
        payload: Optional[Mapping[str, Any]] = None,
        url: str = "",
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.payload = dict(payload or {})
        self.url = url
