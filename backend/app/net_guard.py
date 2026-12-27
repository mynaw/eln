# -*- coding: utf-8 -*-
"""本机请求判定：socket peer 与 Host 头都必须是回环地址。

只看 ``request.client.host`` 会被同机反向代理骗过：反代到 127.0.0.1 后，
所有远端请求的 peer 都是回环。加上 Host 头必须也是 localhost / 127.0.0.1
（测试客户端 testserver）才算是「本机请求」，反代域名 / 局域网 IP 不算。
"""
from __future__ import annotations

from urllib.parse import urlsplit

_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "testserver")
_LOOPBACK_PEERS = ("127.0.0.1", "::1", "localhost", "testclient")
# 请求一旦带反代转发头，就不再视为本机：同机反代也会把远端请求的 peer
# 改写成回环，单看 peer/Host 挡不住这种透传。
_FORWARDED_HEADERS = (
    "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
    "x-forwarded-port", "x-real-ip",
)


def hostname_of(host_header: str) -> str:
    try:
        return (urlsplit("//" + str(host_header or "").strip()).hostname or "").lower()
    except ValueError:
        return ""


def has_forwarded_headers(request) -> bool:
    headers = getattr(request, "headers", None)
    if headers is None:
        return False
    return any(name in headers for name in _FORWARDED_HEADERS)


def is_local_request(request) -> bool:
    """仅当请求来自回环 socket 且 Host 头也是回环名字时返回 True。"""
    if has_forwarded_headers(request):
        return False
    peer = request.client.host if request.client else ""
    if peer not in _LOOPBACK_PEERS:
        return False
    name = hostname_of(request.headers.get("host", ""))
    return name in _LOOPBACK_HOSTS
