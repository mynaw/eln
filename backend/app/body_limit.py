# -*- coding: utf-8 -*-
"""请求体大小限制（纯 ASGI 中间件）。

FastAPI/Starlette 在进入路由函数前就会解析完 multipart / JSON 请求体，
所以单靠路由内检查无法阻止超大请求先落盘。本中间件在解析前根据
Content-Length 提前拒绝，并在没有 Content-Length（chunked）时按实际
读取字节数计数，超限立即中断。

只作用于会接收大请求体的路径，其余接口使用通用 JSON 上限：
  * /api/attachments        旧 base64 JSON（只允许 ≤64MB 文件）
  * /api/attachments/stream 流式 multipart（≤64MB 免 token，>64MB 需 token）
  * /api/import/library     通用库导入（base64 JSON，文件 ≤20MB）
  * /api/import/sdf         旧 SDF 导入（base64 JSON，文件 ≤5MB）
  * 其他 /api/* 的 POST/PUT/PATCH：通用上限 8 MB（未登录的 /api/auth/login
    等也会被挡，避免一个超大请求体在解析阶段就把内存打满）
限制随 write_api / library_import 的常量动态读取，测试中 monkeypatch 也会生效。

防踩坑：>64MB 的 multipart 上传必须在请求头 `X-ELN-Upload-Token` 里携带一次性
授权 token。本中间件在解析 multipart 之前运行，读不到 Form 里的 `auth_token`
字段；只发 Form 不发头会在解析前直接 413。前端 `uploadAttachmentStream()` 同时
发送 Form 字段和该请求头。
"""
from __future__ import annotations

from starlette.responses import JSONResponse

MULTIPART_OVERHEAD_BYTES = 8192
LIBRARY_JSON_OVERHEAD_BYTES = 65536
BASE64_OVERHEAD_BYTES = 8192
# 通用 JSON 请求上限：所有 <64MB 限制之外的其他 /api 写请求都适用
DEFAULT_BODY_LIMIT_BYTES = 8 * 1024 * 1024


class _BodyTooLarge(Exception):
    pass


def _b64_bytes(raw_bytes: int) -> int:
    return ((int(raw_bytes) + 2) // 3) * 4


def _limits_for(path: str):
    """返回 (hard_body_limit, soft_no_token_limit, kind, detail_hard, detail_soft)。"""
    if path == "/api/attachments/stream":
        from . import write_api

        hard = int(write_api.ATTACH_HARD_LIMIT_BYTES)
        soft = int(write_api.ATTACH_LIMIT_BYTES)
        return (
            hard + MULTIPART_OVERHEAD_BYTES,
            soft + MULTIPART_OVERHEAD_BYTES,
            "attachment",
            f"单个附件硬上限 {hard // (1024 * 1024)} MB",
            "单个附件超过 64 MB，需要先确认本次上传授权",
        )
    if path == "/api/attachments":
        from . import write_api

        limit = _b64_bytes(write_api.ATTACH_LIMIT_BYTES) + BASE64_OVERHEAD_BYTES
        return limit, None, "base64", "base64 上传请求超过上限，请改用流式上传接口", ""
    if path == "/api/import/library":
        from .library_import import LIBRARY_MAX_BYTES

        limit = _b64_bytes(LIBRARY_MAX_BYTES) + LIBRARY_JSON_OVERHEAD_BYTES
        return limit, None, "library", "请求体超过库导入上限", ""
    if path == "/api/import/sdf":
        from .features_api import SDF_MAX_BYTES

        limit = _b64_bytes(SDF_MAX_BYTES) + BASE64_OVERHEAD_BYTES
        return limit, None, "sdf", "SDF 请求体超过导入上限（文件 ≤5 MB）", ""
    if path.startswith("/api/"):
        return (DEFAULT_BODY_LIMIT_BYTES, None, "default",
                f"请求体超过 {DEFAULT_BODY_LIMIT_BYTES // (1024 * 1024)} MB 上限", "")
    return None


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        limits = _limits_for(path)
        if limits is None:
            return await self.app(scope, receive, send)
        hard_limit, soft_limit, kind, detail_hard, detail_soft = limits
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        raw_len = headers.get("content-length")
        clen = None
        if raw_len is not None:
            try:
                clen = int(raw_len)
            except ValueError:
                clen = None
        token = (headers.get("x-eln-upload-token") or "").strip()
        # 超 64MB 的 multipart 必须把 token 放在请求头（中间件阶段读不到 Form）；
        # Form 里的 auth_token 仍由路由函数做最终的绑定校验/消费。

        if clen is not None and clen > hard_limit:
            await JSONResponse({"detail": detail_hard}, status_code=413)(scope, receive, send)
            return
        if kind == "attachment" and soft_limit is not None and clen is not None and clen > soft_limit:
            if not token:
                await JSONResponse({"detail": detail_soft}, status_code=413)(scope, receive, send)
                return
            from . import write_api

            if not write_api.upload_token_live(token):
                await JSONResponse(
                    {"detail": "上传授权无效/已过期或与本次文件不匹配，请重新授权"},
                    status_code=413,
                )(scope, receive, send)
                return
        if (kind == "attachment" and soft_limit is not None and clen is None
                and token):
            from . import write_api

            if not write_api.upload_token_live(token):
                await JSONResponse(
                    {"detail": "上传授权无效/已过期或与本次文件不匹配，请重新授权"},
                    status_code=413,
                )(scope, receive, send)
                return

        seen = 0

        async def limited_receive():
            nonlocal seen
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"") or b""
                seen += len(body)
                if seen > hard_limit:
                    raise _BodyTooLarge(detail_hard)
                if (kind == "attachment" and soft_limit is not None
                        and not token and seen > soft_limit):
                    raise _BodyTooLarge(detail_soft)
            return message

        response_started = False

        async def limited_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except _BodyTooLarge as exc:
            if response_started:
                raise
            await JSONResponse({"detail": str(exc)}, status_code=413)(scope, receive, send)
