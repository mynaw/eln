# -*- coding: utf-8 -*-
"""RFC 3161 可信时间戳：最小 DER/CMS 实现，无第三方 ASN.1 依赖。

支持：
  * build_request(digest_hex) → TimeStampReq DER
  * request_timestamp(tsa_url, digest_hex) → 从 TSA 获取 TimeStampToken (DER)
  * verify_timestamp(token_der, digest_hex) → 校验 CMS 签名、messageDigest、
    TSTInfo.messageImprint 与 genTime；任何篡改都返回 ok=False

未配置 TSA 或网络不可用时上层明确标注「本地时间戳」，
绝不伪造 RFC 3161 令牌。
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import os
import secrets
import socket
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

OID_SHA256 = "2.16.840.1.101.3.4.2.1"
OID_SIGNED_DATA = "1.2.840.113549.1.7.2"
OID_TST_INFO = "1.2.840.113549.1.9.16.1.4"
OID_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
OID_SIGNING_TIME = "1.2.840.113549.1.9.5"
OID_CONTENT_TYPE = "1.2.840.113549.1.9.3"


# ---------------------------------------------------------------- DER 基础
def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _len(len(body)) + body


def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _parse(data: bytes, pos: int = 0) -> tuple[int, bytes, int, int]:
    """返回 (tag, body, body_start, next_pos)。"""
    if pos + 2 > len(data):
        raise ValueError("DER 数据过短")
    tag = data[pos]
    l = data[pos + 1]
    p = pos + 2
    if l & 0x80:
        n = l & 0x7F
        if n == 0 or n > 4 or p + n > len(data):
            raise ValueError("非法 DER 长度")
        l = int.from_bytes(data[p:p + n], "big")
        p += n
    if p + l > len(data):
        raise ValueError("DER 长度越界")
    return tag, data[p:p + l], p, p + l


def _children(body: bytes) -> list[tuple[int, bytes, int, int]]:
    out, pos = [], 0
    while pos < len(body):
        t, b, s, nxt = _parse(body, pos)
        out.append((t, b, s, nxt))
        pos = nxt
    return out


def _items(body: bytes) -> list[tuple[int, bytes, bytes]]:
    """返回 [(tag, 完整TLV字节, body字节), ...]。"""
    out, pos = [], 0
    while pos < len(body):
        tag, b, _, nxt = _parse(body, pos)
        out.append((tag, body[pos:nxt], b))
        pos = nxt
    return out


def _seq(*items: bytes) -> bytes:
    return _tlv(0x30, b"".join(items))


def _set(*items: bytes) -> bytes:
    return _tlv(0x31, b"".join(items))


def _int(n: int) -> bytes:
    if n == 0:
        return _tlv(0x02, b"\x00")
    b = n.to_bytes((n.bit_length() + 8) // 8, "big")
    return _tlv(0x02, b)


def _octet(b: bytes) -> bytes:
    return _tlv(0x04, b)


def _bool(v: bool) -> bytes:
    return _tlv(0x01, b"\xff" if v else b"\x00")


def _oid(oid: str) -> bytes:
    parts = [int(x) for x in oid.split(".")]
    out = bytes([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        if p < 0x80:
            out += bytes([p])
        else:
            chunks = []
            while p:
                chunks.append(p & 0x7F)
                p >>= 7
            chunks.reverse()
            out += bytes([c | 0x80 for c in chunks[:-1]] + [chunks[-1]])
    return _tlv(0x06, out)


def _oid_value(body: bytes) -> str:
    vals = list(body)
    first = vals[0]
    parts = [first // 40, first % 40]
    cur = 0
    for b in vals[1:]:
        cur = (cur << 7) | (b & 0x7F)
        if not (b & 0x80):
            parts.append(cur)
            cur = 0
    return ".".join(str(x) for x in parts)


def _utf8(s: str) -> bytes:
    return _tlv(0x0C, s.encode("utf-8"))


def build_request(digest_hex: str) -> bytes:
    digest = bytes.fromhex(digest_hex)
    if len(digest) != 32:
        raise ValueError("RFC 3161 请求需要 SHA-256 摘要（32 字节）")
    alg = _seq(_oid(OID_SHA256), _tlv(0x05, b""))
    imprint = _seq(alg, _octet(digest))
    nonce = secrets.randbits(64)
    return _seq(_int(1), imprint, _int(nonce), _bool(True))


def validate_tsa_url(tsa_url: str) -> tuple[bool, str]:
    """只允许 http/https，且解析出的地址都必须是公网地址（防 SSRF）。

    本机/内网 TSA 测试环境可设 ELN_ALLOW_PRIVATE_TSA=1 显式放行（默认禁止）。
    """
    try:
        p = urlparse((tsa_url or "").strip())
    except ValueError:
        return False, "不是合法 URL"
    if p.scheme not in ("http", "https") or not p.hostname:
        return False, "只支持 http/https 地址"
    if p.username or p.password:
        return False, "地址不能包含用户名/密码"
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError:
        return False, "端口不合法"
    try:
        infos = socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        return False, f"域名无法解析：{p.hostname}"
    if not infos:
        return False, "域名没有可用地址"
    if os.environ.get("ELN_ALLOW_PRIVATE_TSA") != "1":
        for info in infos:
            try:
                ip = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
            except ValueError:
                return False, "地址格式异常"
            if not ip.is_global:
                return False, "不能指向本机、内网或保留地址"
    return True, ""


def request_timestamp(tsa_url: str, digest_hex: str, timeout: float = 8.0) -> dict:
    """向 TSA 请求时间戳；返回 {ok, token_b64, gen_time, message, status}。"""
    ok_url, why = validate_tsa_url(tsa_url)
    if not ok_url:
        return {"ok": False, "message": "TSA 地址不允许：" + why}
    req = build_request(digest_hex)
    try:
        resp = requests.post(tsa_url, data=req,
                             headers={"Content-Type": "application/timestamp-query"},
                             timeout=timeout, allow_redirects=False)
        if resp.status_code < 200 or resp.status_code >= 300:
            return {"ok": False, "message": f"TSA 返回 HTTP {resp.status_code}"}
        t, body, _, _ = _parse(resp.content)
        if t != 0x30:
            return {"ok": False, "message": "TSA 响应不是 TimeStampResp"}
        fields = _children(body)
        status_seq = fields[0][1]
        status = _children(status_seq)[0][1]
        code = int.from_bytes(status, "big")
        if code not in (0, 1) or len(fields) < 2:
            return {"ok": False, "message": f"TSA 拒绝请求（status={code}）"}
        # ContentInfo 是 TimeStampResp 的第二个元素，需取完整 TLV 字节
        token = resp.content[fields[1][2] - _der_header_len(resp.content, fields[1][2]):fields[1][3]]
        v = verify_timestamp(token, digest_hex)
        if not v["ok"]:
            return {"ok": False, "message": "TSA 令牌校验失败：" + v["message"]}
        return {"ok": True, "token_b64": base64.b64encode(token).decode("ascii"),
                "gen_time": v["gen_time"], "status": code}
    except Exception as exc:                      # noqa: BLE001
        return {"ok": False, "message": str(exc)[:200]}


def _der_header_len(data: bytes, body_start: int) -> int:
    """由 body_start 反推 TLV 头长度（tag + length）。"""
    tag_len = 1
    p = tag_len
    l = data[p]
    if l & 0x80:
        p += 1 + (l & 0x7F)
    else:
        p += 1
    assert p == body_start, "DER 偏移不一致"
    return p


def _find_oid(nodes, oid: str) -> bytes | None:
    for t, b, s, nxt in nodes:
        if t == 0x06 and _oid_value(b) == oid:
            return b
    return None


def _parse_gen_time(text: str) -> datetime:
    """UTCTime（13 位，YYMMDD…）或 GeneralizedTime（15 位，YYYYMMDD…）→ UTC。"""
    fmt = "%y%m%d%H%M%SZ" if len(text) == 13 else "%Y%m%d%H%M%SZ"
    return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)


def _load_trusted_roots(trusted_roots) -> list:
    """返回受信任根证书列表：显式传入优先，其次 ELN_TSA_CA_FILE，最后 certifi。"""
    from cryptography import x509
    out = []
    if trusted_roots is not None:
        for item in trusted_roots:
            if isinstance(item, x509.Certificate):
                out.append(item)
            elif isinstance(item, (bytes, bytearray)):
                data = bytes(item)
                out.extend(x509.load_pem_x509_certificates(data)
                           if b"BEGIN CERTIFICATE" in data else
                           [x509.load_der_x509_certificate(data)])
        return out
    env_path = os.environ.get("ELN_TSA_CA_FILE", "").strip()
    if env_path:
        path = Path(env_path)
    else:
        try:
            import certifi
            path = Path(certifi.where())
        except Exception:                       # noqa: BLE001
            return []
    try:
        data = path.read_bytes()
    except OSError:
        return []
    if b"BEGIN CERTIFICATE" in data:
        out.extend(x509.load_pem_x509_certificates(data))
    else:
        try:
            out.append(x509.load_der_x509_certificate(data))
        except Exception:                       # noqa: BLE001
            return []
    return out


def _cert_valid_at(cert, when: datetime) -> bool:
    try:
        return cert.not_valid_before_utc <= when <= cert.not_valid_after_utc
    except Exception:                           # noqa: BLE001
        return False


def _is_ca(cert) -> bool:
    from cryptography import x509
    try:
        bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        if not bc.ca:
            return False
    except Exception:                           # noqa: BLE001
        return False
    try:
        ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        if not ku.key_cert_sign:
            return False
    except Exception:                           # noqa: BLE001
        pass
    return True


def _signed_by(child, issuer) -> bool:
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    try:
        pub = issuer.public_key()
        if isinstance(pub, rsa.RSAPublicKey):
            pub.verify(child.signature, child.tbs_certificate_bytes,
                       padding.PKCS1v15(), child.signature_hash_algorithm)
        elif isinstance(pub, ec.EllipticCurvePublicKey):
            pub.verify(child.signature, child.tbs_certificate_bytes,
                       ec.ECDSA(child.signature_hash_algorithm))
        else:
            return False
        return True
    except Exception:                           # noqa: BLE001
        return False


def _chain_trusted(signer_cert, pool: list, roots: list, when: datetime) -> bool:
    """从 signer_cert 沿签发关系找到受信任根；校验有效期/CA/证书签名。"""
    from cryptography.hazmat.primitives import hashes
    root_fps = {r.fingerprint(hashes.SHA256()) for r in roots}
    fp = lambda c: c.fingerprint(hashes.SHA256())   # noqa: E731

    def walk(cert, depth: int) -> bool:
        if not _cert_valid_at(cert, when):
            return False
        if fp(cert) in root_fps:
            return True
        if depth >= 6:
            return False
        for parent in roots + pool:
            if fp(parent) == fp(cert) or parent.subject != cert.issuer:
                continue
            if not _is_ca(parent) or not _signed_by(cert, parent):
                continue
            if walk(parent, depth + 1):
                return True
        return False

    return walk(signer_cert, 0)


def _is_timestamp_signer(cert) -> bool:
    from cryptography import x509
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if x509.oid.ExtendedKeyUsageOID.TIME_STAMPING not in eku:
            return False
    except Exception:                           # noqa: BLE001
        return False
    try:
        ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        if not ku.digital_signature:
            return False
    except Exception:                           # noqa: BLE001
        pass
    return True


def verify_timestamp(token_der: bytes, digest_hex: str, trusted_roots=None) -> dict:
    """校验 RFC 3161 TimeStampToken 的摘要绑定、CMS 签名与受信任证书链。

    自签名证书/自带但未受信任的证书不再被接受。受信任根来源：显式传入
    trusted_roots，或环境变量 ELN_TSA_CA_FILE（PEM/DER），否则系统 certifi 根。
    """
    try:
        want = bytes.fromhex(digest_hex)
        t, ci_body, _, _ = _parse(token_der)
        if t != 0x30:
            raise ValueError("不是 ContentInfo")
        ci = _children(ci_body)
        ct = next((_oid_value(b) for tag, b, _, _ in ci if tag == 0x06), None)
        if ct != OID_SIGNED_DATA:
            raise ValueError("ContentInfo 不是 SignedData")
        _, sd_explicit, _, _ = next((tag, b, s, nxt) for tag, b, s, nxt in ci if tag == 0xA0)
        sd_tag, sd_body, _, _ = _parse(sd_explicit)
        if sd_tag != 0x30:
            raise ValueError("SignedData 不是 SEQUENCE")
        sd = _children(sd_body)
        # SignedData: version, digestAlgorithms, encapContentInfo, [0] certificates, signerInfos
        encap = sd[2][1]
        eci = _children(encap)
        # eContent [0] EXPLICIT OCTET STRING
        econtent_tag = next((b for tag, b, _, _ in eci if tag == 0xA0), None)
        if econtent_tag is None:
            raise ValueError("缺少 eContent")
        et, econtent, _, _ = _parse(econtent_tag)
        if et != 0x04:
            raise ValueError("eContent 不是 OCTET STRING")
        tst = _parse(econtent)
        if tst[0] != 0x30:
            raise ValueError("eContent 不是 TSTInfo SEQUENCE")
        tst_fields = _children(tst[1])
        # TSTInfo: version, policy, messageImprint, serialNumber, genTime, ...
        imprint_seq = next(b for tag, b, _, _ in tst_fields if tag == 0x30)
        imp = _children(imprint_seq)
        # 消息摘要算法必须是 SHA-256（与 _calc 的 32 字节摘要对应）
        try:
            alg_oid = _oid_value(next(b for tag, b, _, _ in _children(imp[0][1])
                                      if tag == 0x06))
            if alg_oid != OID_SHA256:
                raise ValueError("messageImprint 哈希算法不是 SHA-256")
        except StopIteration:
            raise ValueError("messageImprint 缺少算法标识") from None
        hashed = next(b for tag, b, _, _ in imp if tag == 0x04)
        if hashed != want:
            raise ValueError("TSTInfo.messageImprint 与内容哈希不一致")
        gen_body = next(b for tag, b, _, _ in tst_fields if tag == 0x17)
        gen_time = gen_body.decode("ascii")
        gen_dt = _parse_gen_time(gen_time)

        # 提取证书与 SignerInfo
        certs = []
        signer_infos = []
        for idx, (tag, b, _, _) in enumerate(sd):
            if tag == 0xA0:
                # certificates [0] IMPLICIT：内容是若干 DER 证书直接串联
                certs.extend(tlv for ctag, tlv, _ in _items(b) if ctag == 0x30)
            elif tag == 0x31 and idx > 2:
                # 最后一个 SET OF 为 signerInfos（第 2 项 SET 是 digestAlgorithms）
                signer_infos.extend(c[1] for c in _children(b) if c[0] == 0x30)
        if not signer_infos or not certs:
            raise ValueError("缺少 SignerInfo 或签名证书")
        si = _children(signer_infos[0])
        attrs = next((b for tag, b, _, _ in si if tag == 0xA0), None)
        sig = next((b for tag, b, _, _ in si if tag == 0x04), None)
        if attrs is None or sig is None:
            raise ValueError("SignerInfo 缺少 signedAttrs 或 signature")
        # messageDigest 属性必须等于 eContent 的 SHA-256
        md_ok = False
        for _, ab, _, _ in _children(attrs):
            a = _children(ab)
            oid_b = next((b for tag, b, _, _ in a if tag == 0x06), None)
            if oid_b and _oid_value(oid_b) == OID_MESSAGE_DIGEST:
                vals = _children(next(b for tag, b, _, _ in a if tag == 0x31))
                val = next((b for tag, b, _, _ in vals if tag == 0x04), b"")
                if val == hashlib.sha256(econtent).digest():
                    md_ok = True
        if not md_ok:
            raise ValueError("CMS messageDigest 校验失败")

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding, ec, rsa

        roots = _load_trusted_roots(trusted_roots)
        if not roots:
            raise ValueError("未配置受信任的 TSA 根证书（ELN_TSA_CA_FILE）")
        # RFC 3161 要求 signedAttrs 含 content-type = id-ct-TSTInfo
        ct_ok = False
        for _, ab, _, _ in _children(attrs):
            a = _children(ab)
            oid_b = next((b for tag, b, _, _ in a if tag == 0x06), None)
            if oid_b and _oid_value(oid_b) == OID_CONTENT_TYPE:
                vals = _children(next(b for tag, b, _, _ in a if tag == 0x31))
                val = _oid_value(next(b for tag, b, _, _ in vals if tag == 0x06)) \
                    if any(tag == 0x06 for tag, _, _, _ in vals) else ""
                ct_ok = val == OID_TST_INFO
        if not ct_ok:
            raise ValueError("CMS signedAttrs 缺少正确的 content-type（TSTInfo）")

        pool = []
        last_err = None
        attrs_der = _tlv(0x31, attrs)               # signedAttrs 签名时按 SET OF 编码
        signer_cert = None
        for cert_der in certs:
            try:
                cert = x509.load_der_x509_certificate(cert_der)
                pool.append(cert)
                pub = cert.public_key()
                if isinstance(pub, rsa.RSAPublicKey):
                    pub.verify(sig, attrs_der, padding.PKCS1v15(), hashes.SHA256())
                elif isinstance(pub, ec.EllipticCurvePublicKey):
                    pub.verify(sig, attrs_der, ec.ECDSA(hashes.SHA256()))
                else:
                    continue
                signer_cert = cert
                break
            except Exception as exc:                # noqa: BLE001
                last_err = exc
        if signer_cert is None:
            raise ValueError(f"CMS 签名验证失败：{last_err}")
        if not _is_timestamp_signer(signer_cert):
            raise ValueError("TSA 签名证书不具备 timeStamping 扩展用途")
        if not _cert_valid_at(signer_cert, gen_dt):
            raise ValueError("TSA 签名证书在 genTime 时不在有效期内")
        if not _chain_trusted(signer_cert, pool, roots, gen_dt):
            raise ValueError("TSA 证书链不受信任（自签名或未配置受信任 CA）")
        return {"ok": True, "gen_time": gen_time,
                "signer": signer_cert.subject.rfc4514_string()}
    except Exception as exc:                       # noqa: BLE001
        return {"ok": False, "message": str(exc)[:200]}
