# -*- coding: utf-8 -*-
"""CAS 号 -> SMILES。

chem.py 保持纯 RDKit / 纯离线，所有联网查询都放在这里。只有输入长得像
CAS（如 64-17-5、7732-18-5）才会调用；命中 cas_cache.json 就不联网。

调用方必须把 resolve() 放进后台线程，别卡住 Tk 主线程。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from paths import app_dir

HERE = app_dir()


def _cache_path() -> str:
    """缓存放在当前数据目录（ELN_DATA / app DATA_DIR），不要写源码/安装目录。"""
    env = os.environ.get("ELN_DATA")
    if env:
        return os.path.join(env, "cas_cache.json")
    try:
        from app.config import DATA_DIR  # noqa: PLC0415

        return os.path.join(str(DATA_DIR), "cas_cache.json")
    except Exception:                      # noqa: BLE001 —— 独立脚本运行时退回旧位置
        return os.path.join(HERE, "cas_cache.json")


CACHE_PATH = _cache_path()
CACHE_LOCK = threading.RLock()
CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")
UA = "ELN/1.0 (local single-user)"
# 2026-12-19：Cactus 近年开始不稳定，8s 白等太久；下调到 3s，靠 PubChem 兜底。
TIMEOUT = 3


def _clean(text: str) -> str:
    """允许 'CAS: 64-17-5' 这种写法。"""
    t = (text or "").strip().replace(" ", "")
    return re.sub(r"(?i)^cas[:#]?", "", t)


# ---------------------------------------------------------------- CAS Common Chemistry
# 复用 01_SMILES转Excel结构式 里已验证的 CAS CC 官方 API 通道。
# 密钥不写进源码：环境变量 > data/cas_api.enc（DPAPI 本机加密）>
# data/cas_api.json（明文回退）> 相邻 01 项目的 cas_api.json。
_CASCC_FIELDS = ("canonicalsmile", "isomericsmiles", "canonicalsmiles",
                 "smilesstring", "smiles", "smile")
_SIBLING_API = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                            "01_SMILES转Excel结构式", "cas_api.json")


def _data_dir() -> str:
    """数据目录（与 _cache_path 一致：ELN_DATA / app.config.DATA_DIR / HERE）。"""
    env = os.environ.get("ELN_DATA")
    if env:
        return env
    try:
        from app.config import DATA_DIR  # noqa: PLC0415

        return str(DATA_DIR)
    except Exception:                      # noqa: BLE001
        return HERE


def _dpapi_decrypt(path: str) -> dict | None:
    """用当前 Windows 用户级 DPAPI 解出 cas_api.enc 里的 JSON。

    只在 Windows + 装了 pywin32 时可用；失败返回 None（调用方回退明文文件）。
    """
    try:
        import win32crypt
        blob = open(path, "rb").read()
        raw = win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]
        d = json.loads(raw.decode("utf-8-sig"))
        return d if isinstance(d, dict) else None
    except Exception:                      # noqa: BLE001 —— 换机器/换用户解不开
        return None


def _config_from_file(d: dict, cfg: dict) -> dict:
    for k in ("url", "key", "provider", "origin"):
        if not cfg.get(k) and d.get(k):
            cfg[k] = str(d[k]).strip()
    return cfg


def _cascc_config() -> dict:
    cfg = {"url": os.environ.get("CAS_API_URL", ""),
           "key": os.environ.get("CAS_API_KEY", ""),
           "provider": os.environ.get("CAS_PROVIDER", ""),
           "origin": os.environ.get("CAS_API_ORIGIN", "")}
    data_dir = _data_dir()
    # 优先级：data/cas_api.enc（DPAPI 密文）→ data/cas_api.json（明文回退）→ 兄弟项目
    for path in (os.path.join(data_dir, "cas_api.enc"),
                 os.path.join(data_dir, "cas_api.json"),
                 _SIBLING_API):
        if path.endswith(".enc"):
            d = _dpapi_decrypt(path)
            if d:
                cfg = _config_from_file(d, cfg)
        else:
            try:
                with open(path, "r", encoding="utf-8-sig") as f:
                    d = json.load(f)
                cfg = _config_from_file(d, cfg)
            except Exception:
                pass
        if cfg.get("url") and cfg.get("key"):
            break
    return cfg


def _find_smiles(obj):
    """在任意 JSON 结构里递归找 SMILES（CAS CC 用 canonicalSmile 单数）。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in _CASCC_FIELDS \
                    and isinstance(v, str) and v.strip():
                return v.strip()
        for v in obj.values():
            got = _find_smiles(v)
            if got:
                return got
    elif isinstance(obj, list):
        for v in obj:
            got = _find_smiles(v)
            if got:
                return got
    return None


def _smiles_from_inchi(inchi: str):
    """CAS 给的 SMILES 价键不合法时，用同一响应的 InChI 经 RDKit 重建。"""
    if not inchi:
        return None
    try:
        from rdkit import Chem
        m = Chem.MolFromInchi(str(inchi).strip())
        return Chem.MolToSmiles(m) if m is not None else None
    except Exception:
        return None


def _rdkit_ok(smiles: str) -> bool:
    try:
        from rdkit import Chem, RDLogger
        RDLogger.DisableLog("rdApp.*")
        return Chem.MolFromSmiles(smiles) is not None
    except Exception:
        return True                      # 没装 RDKit 时当通过


def from_cascc(cas: str) -> str | None:
    """CAS Common Chemistry 官方 API：detail → search 两步，带 key 与 x-origin 头。"""
    import urllib.error
    cfg = _cascc_config()
    url, key = cfg.get("url", ""), cfg.get("key", "")
    if not url or not key:
        return None
    origin = cfg.get("origin", "")
    headers = {"User-Agent": "ELN/1.0", "Accept": "application/json",
               "X-API-KEY": key, "api-key": key}
    if origin:
        headers["x-origin"] = origin     # CAS CC 强制要求，缺了直接 401

    def get(u):
        for attempt in range(3):
            last = None
            try:
                req = urllib.request.Request(u, headers=headers)
                with urllib.request.urlopen(req, timeout=20) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 403, 404):
                    raise
                last = e
            except Exception as e:
                last = e
            if attempt < 2:
                time.sleep(1.2 * (attempt + 1))
        raise last if last else RuntimeError("CAS CC 请求失败")

    try:
        base = url.rstrip("/")
        d = get(base + "/detail?cas_rn=" + urllib.parse.quote(cas))
        smi = _find_smiles(d)
        if smi and not _rdkit_ok(smi):
            fixed = _smiles_from_inchi(d.get("inchi") if isinstance(d, dict) else None)
            if fixed:
                return fixed
        if smi:
            return smi
        d2 = get(base + "/search?q=" + urllib.parse.quote(cas))
        return _find_smiles(d2)
    except Exception:
        return None


def is_cas(text: str) -> bool:
    return bool(CAS_RE.match(_clean(text)))


# 进程内缓存（2026-12-19）：避免每次 resolve 都读磁盘 JSON；写入时同步更新内存。
# 2026-12-24 起与 JSME2Excel 的本地 CAS 库双向共享：
#   _load() 补入 sqlite 中多出的条目；remember() 同步 upsert 回 sqlite。
_SHARED_SQLITE = os.environ.get("JSME2EXCEL_CAS_DB") or os.path.join(
    os.environ.get("PROGRAMDATA") or r"C:\ProgramData", "jsme2excel", "cas_cache.sqlite")
_cache: dict | None = None
_cache_mtime: float | None = None
_shared_mtime: float | None = None


def _sqlite_mtime() -> float | None:
    try:
        return os.path.getmtime(_SHARED_SQLITE) if os.path.isfile(_SHARED_SQLITE) else None
    except OSError:
        return None


def _load() -> dict:
    global _cache, _cache_mtime, _shared_mtime
    path = _cache_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    smtime = _sqlite_mtime()
    if _cache is not None and _cache_mtime == mtime and _shared_mtime == smtime:
        return _cache
    if mtime is None:
        d = {}
    else:
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            d = d if isinstance(d, dict) else {}
        except Exception:
            d = {}
    # JSME2Excel 侧可能新增了 CAS：只读补缺，不覆盖 json 中已有有效结果
    if smtime is not None:
        try:
            import sqlite3
            con = sqlite3.connect(Path(_SHARED_SQLITE).resolve().as_uri() + "?mode=ro",
                                  uri=True, timeout=5)
            try:
                for cas, smiles in con.execute(
                        "SELECT cas, smiles FROM cas_cache "
                        "WHERE smiles IS NOT NULL AND TRIM(smiles) <> ''"):
                    cas = str(cas).strip()
                    if cas and not str((d.get(cas) or {}).get("smiles") or "").strip():
                        d[cas] = {"smiles": str(smiles).strip(),
                                  "source": "本地共享缓存", "ts": ""}
            finally:
                con.close()
        except Exception:
            pass
    _cache, _cache_mtime, _shared_mtime = d, mtime, smtime
    return d


def _save(d: dict):
    global _cache, _cache_mtime
    path = _cache_path()
    tmp = None
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
        _cache = d
        try:
            _cache_mtime = os.path.getmtime(path)
        except OSError:
            _cache_mtime = None
    except Exception:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        pass                      # 缓存写不了不影响主流程


def _remember_shared(cas: str, smiles: str, source: str) -> None:
    """把新解析结果同步到 JSME2Excel 的 sqlite，使两边新增自动互通。"""
    if not os.path.isfile(_SHARED_SQLITE):
        return
    try:
        import sqlite3
        con = sqlite3.connect(_SHARED_SQLITE, timeout=5)
        try:
            con.execute(
                "INSERT INTO cas_cache(cas, smiles, name, cid, source, ts) "
                "VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(cas) DO UPDATE SET "
                "  smiles=excluded.smiles, source=excluded.source, ts=excluded.ts",
                (cas, smiles, "", "", source, time.strftime("%Y-%m-%d %H:%M:%S")))
            con.commit()
        finally:
            con.close()
    except Exception:
        pass                      # 共享库不可用时不影响 23 自身缓存


def remember(cas: str, smiles: str, source: str):
    with CACHE_LOCK:
        d = dict(_load())
        key = _clean(cas)
        d[key] = {"smiles": smiles, "source": source,
                  "ts": time.strftime("%Y-%m-%d %H:%M")}
        _save(d)
        _remember_shared(key, smiles, source)


def _get(url: str, timeout: int = TIMEOUT) -> str:
    req = urllib.request.Request(
        url, headers={"User-Agent": UA,
                      "Accept": "application/json, text/plain, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def from_cactus(cas: str) -> str | None:
    """NCI Cactus：一次请求直接返回 SMILES，最快。"""
    try:
        s = _get("https://cactus.nci.nih.gov/chemical/structure/"
                 + urllib.parse.quote(cas, safe="") + "/smiles").strip()
        if not s or s.startswith("<") or "\n" in s:
            return None
        return s
    except Exception:
        return None


def from_pubchem(cas: str) -> str | None:
    """PubChem PUG-REST 兜底，并尽量核对别名里确实有这个 CAS。"""
    try:
        q = urllib.parse.quote(cas, safe="")
        d = json.loads(_get(
            "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/" + q
            + "/property/SMILES,IsomericSMILES,Title/JSON"))
        p = (d.get("PropertyTable", {}).get("Properties") or [{}])[0]
        smi = p.get("SMILES") or p.get("IsomericSMILES")
        cid = p.get("CID")
        if not smi or not cid:
            return None
        try:
            syn = json.loads(_get(
                f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid}"
                "/synonyms/JSON"))
            names = (syn.get("InformationList", {}).get("Information")
                     or [{}])[0].get("Synonym", [])
            if names and cas not in names:
                return None        # 疑似同名误配
        except Exception:
            pass                  # 别名接口挂了不否定主结果
        return smi
    except Exception:
        return None


def resolve(text: str, use_network: bool = True):
    """CAS -> (smiles, 来源/失败原因)。失败时 smiles 为 None。

    2026-12-19：Cactus 与 PubChem 改为并行兜底——Cactus 近年开始不稳、
    常白等超时，串行会把「Cactus 超时 + PubChem 请求」叠成 15 秒；并行后
    谁先返回合法 SMILES 用谁，最多等较慢的那个。CAS CC 有 key 时仍优先单独试
    （官方库最权威，且内部有重试）。
    """
    cas = _clean(text)
    if not is_cas(cas):
        return None, "不是 CAS 格式"
    hit = _load().get(cas)
    if hit and hit.get("smiles"):
        return hit["smiles"], "本地缓存"
    if not use_network:
        return None, "本地无缓存且未联网"

    # CAS Common Chemistry 官方库优先（有 key 时），比 Cactus/PubChem 权威
    smi = from_cascc(cas)
    if smi:
        remember(cas, smi, "CAS Common Chemistry")
        return smi, "CAS Common Chemistry"

    # Cactus / PubChem 并行兜底：谁先回合法 SMILES 用谁
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut_cactus = pool.submit(from_cactus, cas)
        fut_pubchem = pool.submit(from_pubchem, cas)
        # 等两个都结束（各自最多约 3s + pubchem 两次请求），取优先级更高的
        done, _ = concurrent.futures.wait(
            [fut_cactus, fut_pubchem], return_when=concurrent.futures.ALL_COMPLETED)
        cactus_smi = fut_cactus.result() if fut_cactus in done else None
        pubchem_smi = fut_pubchem.result() if fut_pubchem in done else None

    # Cactus 更快更简洁，优先它；否则 PubChem（PubChem 有别名核对更可靠）
    for smi, source in ((cactus_smi, "Cactus"), (pubchem_smi, "PubChem")):
        if smi:
            remember(cas, smi, source)
            return smi, "NCI Cactus" if source == "Cactus" else "PubChem"
    return None, "在线库未收录或网络不通"
