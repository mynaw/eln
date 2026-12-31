# -*- coding: utf-8 -*-
"""导出：直接复用 22_ELN 的 recexport（PDF/DOCX）与 packexport（Markdown 包）。

不重写导出，是为了保住已经调好的版式（结构图、组成表、笔记块、附件清单）。
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
import shutil
import tempfile
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .config import db_path
from .service import open_store, src_import

router = APIRouter(prefix="/api/export")

# 导出上限（2026-12-19）：整库/集合导出太多记录会长时间占 CPU/磁盘，
# 与 import_sdf 的 5MB/1000 条上限对称。超限返回 413，提示分集合导出。
_EXPORT_MAX_RECORDS = 2000


def exports_dir() -> Path:
    """导出文件目录：跟随当前库所在目录（多账户各自隔离）。"""
    d = Path(db_path()).parent / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def enforce_export_quota(path: Path) -> None:
    """账户模式下复核 exports/ 配额；超限删除本次产物并返回 413。

    配额把 exports/ 计入占用（auth.usage_mb），但导出产物是落盘文件，必须在
    文件写完后复核，否则子账号可无限导出把配额顶爆（2026-12-30 审查）。
    管理员 / 无配额（quota_mb=0）账户不受影响。
    """
    from . import auth
    user = auth.current()
    if not user or not user.get("quota_mb"):
        return
    auth.invalidate_usage_cache(user["id"])
    err = auth.quota_blocker(user["id"])
    if err:
        try:
            path.unlink(missing_ok=True)
        finally:
            auth.invalidate_usage_cache(user["id"])
        raise HTTPException(413, err)


def _safe(name: str, fallback: str = "export") -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (name or "").strip())
    # 纯点号/尾部点号会变成 . / .. 或 Windows 非法名，也可能造成 zip 路径越界
    s = s.rstrip(". ")
    if s in (".", "..") or not s:
        s = ""
    return s[:80] or fallback


def _unique_path(out_dir: Path, stem: str, ext: str) -> Path:
    """同名导出不覆盖：已存在同名文件时追加 (2)、(3)…"""
    p = out_dir / f"{stem}{ext}"
    i = 2
    while p.exists():
        p = out_dir / f"{stem} ({i}){ext}"
        i += 1
    return p


def _disposition(filename: str) -> dict:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}


@router.get("/record/{kind}/{oid}")
def export_record(kind: str, oid: int, fmt: str = Query("md")):
    owner = "sample" if kind.startswith("sample") else "reaction"
    fmt = fmt.lower()
    if fmt not in ("md", "pdf", "docx"):
        raise HTTPException(400, "fmt 只支持 md / pdf / docx")

    markdown: str | None = None
    page: dict | None = None

    # 关键：只把「读库」放在锁里。build_pdf 要 3–4 秒（排版 + 画结构），
    # 之前是在 with 里面跑的，整库写锁被它按住，别的请求全排在后面。
    with open_store(write=False) as (st, _):
        if fmt == "md":
            pk = src_import("packexport")
            try:
                package = pk.gather(st, owner, oid)
            except ValueError as exc:
                raise HTTPException(413, str(exc))
            if package is None:
                raise HTTPException(404, "记录不存在")
            title = package.get("title") or f"{owner}-{oid}"
            markdown = pk.record_markdown(package)
        else:
            rx = src_import("recexport")
            page = rx.gather(st, owner, oid, att_paths=True)
            if page is None:
                raise HTTPException(404, "记录不存在")
            title = _safe(str(page.get("title") or f"{owner}-{oid}"))

    if markdown is not None:
        return Response(
            content=markdown.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers=_disposition(_safe(title) + ".md"),
        )

    tmpdir = tempfile.mkdtemp(prefix="eln2-exp-")
    path = os.path.join(tmpdir, f"{title}.{fmt}")
    try:
        if fmt == "docx":
            rx.build_docx(page, path)
            # 把结构图升级为矢量（SVG svgBlip + PNG fallback）；PDF 侧
            # recexport.build_pdf 本来就直嵌 SVG，是矢量。
            from .docx_vector import inject_svg
            inject_svg(path, page.get("image_svg"))
        else:
            rx.build_pdf(page, path)
    except Exception as exc:                      # noqa: BLE001
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(500, f"导出失败：{exc}")
    media = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"
             if fmt == "docx" else "application/pdf")
    return FileResponse(
        path,
        media_type=media,
        filename=f"{title}.{fmt}",
        background=BackgroundTask(shutil.rmtree, tmpdir, True),
    )


def _snapshot_backup(tmpdir: Path) -> tuple[Path, Path | None, int]:
    """在写锁内做 SQLite 在线备份 + 附件快照；返回 (eln.db, attachments, 附件数)。

    2026-12-19 审查修复：锁内同时完成备份与附件复制，避免枚举附件后并发删除
    导致失败或 zip 与库不一致。压缩一律放到锁外执行。
    """
    with open_store() as (st, _):
        attach = Path(st.attach_dir)
        snap = tmpdir / "eln.db"
        st.backup_to(str(snap))                # SQLite 在线备份，避免拷到写一半的库
        dst_attach = tmpdir / "attachments"
        n_attach = 0
        if attach.is_dir():
            for f in attach.rglob("*"):
                if not f.is_file():
                    continue
                dst = dst_attach / f.relative_to(attach)
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(f, dst)
                    n_attach += 1
                except FileNotFoundError:
                    continue                   # 并发的个别缺失不致命
    return snap, (dst_attach if dst_attach.is_dir() else None), n_attach


def _zip_backup(snap: Path, dst_attach: Path | None, out: Path) -> int:
    import zipfile

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(snap, "eln.db")
        n = 1
        if dst_attach is not None:
            for f in dst_attach.rglob("*"):
                if f.is_file():
                    zf.write(f, "attachments/" + f.relative_to(dst_attach).as_posix())
                    n += 1
    return n


@router.get("/backup")
def export_backup():
    """整库备份下载（网页端/直接 API）：eln.db + attachments 打成一个 zip。"""
    import tempfile

    tmpdir = Path(tempfile.mkdtemp(prefix="eln2-bak-"))
    try:
        snap, dst_attach, _ = _snapshot_backup(tmpdir)
        out = tmpdir / "ELN2-backup.zip"
        try:
            _zip_backup(snap, dst_attach, out)
        except Exception as exc:                  # noqa: BLE001
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise HTTPException(500, f"整库备份打包失败：{exc}") from exc
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    name = f"ELN2-backup-{datetime.now():%Y%m%d-%H%M}.zip"
    return FileResponse(str(out), media_type="application/zip", filename=name,
                        background=BackgroundTask(shutil.rmtree, str(tmpdir), True))


@router.post("/backup-to-disk")
def export_backup_to_disk():
    """侧栏「备份」：直接落盘到项目内 Downloads/，不依赖 WebView2 下载弹窗。

    pywebview 6.2.1 默认 ALLOW_DOWNLOADS=False，桌面端 <a href> 下载会被静默
    取消；这条接口把 zip 直接写到磁盘并返回真实路径，确保「点了就有备份」。
    目录可用 ELN_BACKUP_DOWNLOAD_DIR 覆盖（测试隔离）。
    """
    import secrets
    import tempfile

    from . import auth
    from .config import DATA_DIR, auth_on

    base_dest = Path(os.environ.get("ELN_BACKUP_DOWNLOAD_DIR")
                     or (DATA_DIR.parent / "Downloads"))
    # 账户模式下按账户分目录并纳入该账户配额，避免低权限账号反复写共享
    # Downloads 绕过配额/管理员面板（2026-12-30 复审 R2）。
    me = auth.current() if auth_on() else None
    dest_dir = base_dest / "users" / me["id"] if me else base_dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    if me and me.get("quota_mb"):
        auth.invalidate_usage_cache(me["id"])
        pre = auth.quota_blocker(me["id"])
        if pre:
            raise HTTPException(413, pre)
    tmpdir = Path(tempfile.mkdtemp(prefix="eln2-bak-"))
    try:
        snap, dst_attach, n_attach = _snapshot_backup(tmpdir)
        name = f"ELN2-backup-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}.zip"
        out = dest_dir / name
        try:
            n_files = _zip_backup(snap, dst_attach, out)
        except Exception as exc:                  # noqa: BLE001
            out.unlink(missing_ok=True)
            raise HTTPException(500, f"整库备份打包失败：{exc}") from exc
        if me and me.get("quota_mb"):
            auth.invalidate_usage_cache(me["id"])
            err = auth.quota_blocker(me["id"])
            if err:
                out.unlink(missing_ok=True)
                auth.invalidate_usage_cache(me["id"])
                raise HTTPException(413, err)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"ok": True, "name": name, "path": str(out.resolve()),
            "size": out.stat().st_size, "files": n_files, "attachments": n_attach}


@router.get("/collection/{cid}")
def export_collection(cid: int, fmt: str = Query("zip")):
    """整个集合打成 Markdown 包（zip），人可读，不依赖本程序。"""
    if fmt != "zip":
        raise HTTPException(400, "集合目前只支持 zip（Markdown 包）")
    with open_store(write=False) as (st, _):
        coll = st.one("SELECT id, name, kind FROM collections WHERE id=?", (cid,))
        if coll is None:
            raise HTTPException(404, "集合不存在")
        pk = src_import("packexport")
        packages = []
        ids = pk.collection_ids(st, cid)      # 按库类型取数：药剂库不串其它库，反应库只带关联药剂
        if len(ids["reaction"]) > _EXPORT_MAX_RECORDS:
            raise HTTPException(
                413, f"集合内反应超过 {_EXPORT_MAX_RECORDS} 条，请分批导出")
        for owner, oids in (("sample", ids["sample"]), ("reaction", ids["reaction"])):
            for oid in oids:
                it = st.sample(oid) if owner == "sample" else st.reaction(oid)
                if it is None:
                    continue
                try:
                    pkg = pk.gather(st, owner, it["id"])
                except ValueError as exc:
                    raise HTTPException(413, str(exc))
                if pkg:
                    packages.append(pkg)
        if not packages:
            raise HTTPException(400, "这个集合里还没有记录")
        name = _safe(coll["name"], "collection")

    # 打包在锁外做，避免占着写锁
    tmpdir = tempfile.mkdtemp(prefix="eln2-zip-")
    path = os.path.join(tmpdir, f"{name}.zip")
    try:
        pk.write_markdown_zip(packages, path, root=name)
    except Exception as exc:                      # noqa: BLE001
        shutil.rmtree(tmpdir, ignore_errors=True)   # 失败不留临时目录
        raise HTTPException(500, f"集合导出失败：{exc}")
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"{name}.zip",
        background=BackgroundTask(shutil.rmtree, tmpdir, True),
    )


@router.get("/eln")
def export_eln(
    collection: str | None = Query(None, description="集合 id，不给=整库"),
    kind: str | None = Query(None, description="sample / reaction，配 oid 导出单条"),
    oid: int | None = Query(None),
    ids: str | None = Query(None, description="逗号分隔的反应 id；只导出所选反应及关联药剂"),
):
    """.eln 标准包（RO-Crate 1.1，跨 ELN 交换格式）。整库 / 集合 / 单条 / 所选反应。

    复用 22_ELN 的 packexport.export_eln_zip，不改上游。文件扩展名用 .eln.zip，
    内容是标准 zip（ro-crate-metadata.json + records/）。
    """
    with open_store(write=False) as (st, _):
        pk = src_import("packexport")
        coll_id: int | None = None
        owner: str | None = None
        record_id: int | None = None
        selected_ids: list[int] | None = None
        if ids is not None and ids.strip() != "":
            if oid is not None or (collection is not None and collection not in ("all", "")):
                raise HTTPException(400, "ids 不能与 kind/oid 或 collection 同时使用")
            try:
                selected_ids = list(dict.fromkeys(
                    int(part.strip()) for part in ids.split(",") if part.strip()))
            except ValueError:
                raise HTTPException(400, "ids 必须是逗号分隔的数字 id")
            if not selected_ids:
                raise HTTPException(400, "ids 里没有有效的反应 id")
            if len(selected_ids) > _EXPORT_MAX_RECORDS:
                raise HTTPException(413, f"一次最多选择 {_EXPORT_MAX_RECORDS} 条反应导出")
            label = f"selected-{len(selected_ids)}"
        elif oid is not None:
            owner = "sample" if (kind or "").startswith("sample") else "reaction"
            record_id = oid
            label = f"{owner}-{oid}"
        elif collection is not None and collection not in ("all", ""):
            try:
                coll_id = int(collection)
            except ValueError:
                raise HTTPException(400, "collection 要是数字 id")
            row = st.one("SELECT name FROM collections WHERE id=?", (coll_id,))
            if row is None:
                raise HTTPException(404, "集合不存在")
            label = _safe(row["name"], f"collection-{coll_id}")
            # 只限制反应条数：药剂是全局库，样品再多也不应让集合导出永久 413
            n_reactions = st.one("SELECT COUNT(*) FROM reactions WHERE collection_id=?",
                                 (coll_id,))[0]
            if n_reactions > _EXPORT_MAX_RECORDS:
                raise HTTPException(413, f"集合内反应超过 {_EXPORT_MAX_RECORDS} 条，请分批导出")
        else:
            label = "all"
            # 整库导出同样只限制反应条数（药剂全局库不受集合拆分影响）
            n_reactions = st.one("SELECT COUNT(*) FROM reactions")[0]
            if n_reactions > _EXPORT_MAX_RECORDS:
                raise HTTPException(413, f"反应超过 {_EXPORT_MAX_RECORDS} 条，请按集合分批导出")

    # 打包要在 open_store() 块外做（避免长时间占写锁），另开连接给 packexport
    tmpdir = tempfile.mkdtemp(prefix="eln2-eln-")
    path = os.path.join(tmpdir, "export.eln.zip")
    try:
        with open_store(write=False) as (st2, _):
            n = pk.export_eln_zip(st2, path, coll_id=coll_id,
                                  owner_type=owner, oid=record_id,
                                  root_name=f"ELN-{label}",
                                  reaction_ids=selected_ids)
        if not n:
            raise HTTPException(400, "没有可导出的记录")
    except HTTPException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    except ValueError as exc:                     # 附件总大小超限等
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(413, str(exc))
    except Exception as exc:                      # noqa: BLE001
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(500, f".eln 导出失败：{exc}")
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"ELN-{label}.eln.zip",
        background=BackgroundTask(shutil.rmtree, tmpdir, True),
    )


# ---------------------------------------------------------------- 保存到固定目录
# 桌面壳（pywebview/WebView2）的下载会弹「另存为」，用户环境里对话框不出现，
# 文件看似"导出没反应"。这条路径绕开浏览器下载：后端直接写文件到 exports/，
# 前端显示路径并可打开文件夹。

class SaveIn(BaseModel):
    fmt: str                              # docx / pdf / md / eln
    kind: str | None = None               # sample / reaction（单条记录用）
    oid: int | None = None
    collection: str | None = None         # eln 用：集合 id 或 all
    ids: list[int] | None = Field(default=None, max_length=2000)  # eln 用：所选反应 id


def _save_record(owner: str, oid: int, fmt: str, out_dir: Path) -> Path:
    fmt = fmt.lower()
    if fmt not in ("md", "pdf", "docx"):
        raise HTTPException(400, "fmt 只支持 md / pdf / docx")

    with open_store(write=False) as (st, _):
        if fmt == "md":
            pk = src_import("packexport")
            try:
                package = pk.gather(st, owner, oid)
            except ValueError as exc:
                raise HTTPException(413, str(exc))
            if package is None:
                raise HTTPException(404, "记录不存在")
            title = _safe(str(package.get("title") or f"{owner}-{oid}"))
            text = pk.record_markdown(package)
            path = _unique_path(out_dir, title, ".md")
            path.write_text(text, "utf-8")
            return path

        rx = src_import("recexport")
        page = rx.gather(st, owner, oid, att_paths=True)
        if page is None:
            raise HTTPException(404, "记录不存在")
        title = _safe(str(page.get("title") or f"{owner}-{oid}"))

    path = _unique_path(out_dir, title, f".{fmt}")
    try:
        if fmt == "docx":
            rx.build_docx(page, str(path))
            from .docx_vector import inject_svg
            inject_svg(path, page.get("image_svg"))
        else:
            rx.build_pdf(page, str(path))
    except Exception as exc:                      # noqa: BLE001
        raise HTTPException(500, f"导出失败：{exc}")
    return path


def _save_eln(collection: str | None, ids: list[int] | None, out_dir: Path) -> Path:
    with open_store(write=False) as (st, _):
        pk = src_import("packexport")
        coll_id: int | None = None
        selected_ids: list[int] | None = None
        if ids is not None:
            selected_ids = list(dict.fromkeys(int(x) for x in ids))
            if not selected_ids:
                raise HTTPException(400, "没有选择反应，无法导出 .eln")
            if collection and collection not in ("all", ""):
                raise HTTPException(400, "ids 不能与 collection 同时使用")
            if len(selected_ids) > _EXPORT_MAX_RECORDS:
                raise HTTPException(413, f"一次最多选择 {_EXPORT_MAX_RECORDS} 条反应导出")
            n_reactions = len(selected_ids)
            label = _safe(f"ELN-selected-{len(selected_ids)}", "ELN-selected")
        elif collection and collection not in ("all", ""):
            try:
                coll_id = int(collection)
            except ValueError:
                raise HTTPException(400, "collection 要是数字 id")
            if st.one("SELECT id FROM collections WHERE id=?", (coll_id,)) is None:
                raise HTTPException(404, "集合不存在")
            n_reactions = st.one("SELECT COUNT(*) FROM reactions WHERE collection_id=?",
                                 (coll_id,))[0]
            label = _safe(f"ELN-{coll_id}", "ELN-all")
        else:
            n_reactions = st.one("SELECT COUNT(*) FROM reactions")[0]
            label = _safe("ELN-all", "ELN-all")
        if n_reactions > _EXPORT_MAX_RECORDS:
            raise HTTPException(413, f"反应超过 {_EXPORT_MAX_RECORDS} 条，请分批导出")

    path = _unique_path(out_dir, label, ".eln.zip")
    try:
        with open_store(write=False) as (st2, _):
            n = pk.export_eln_zip(st2, str(path), coll_id=coll_id,
                                  root_name=label, reaction_ids=selected_ids)
        if not n:
            raise HTTPException(400, "没有可导出的记录")
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except ValueError as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(413, str(exc))
    except Exception as exc:                      # noqa: BLE001
        path.unlink(missing_ok=True)
        raise HTTPException(500, f".eln 导出失败：{exc}")
    return path


def _save_standard(owner: str, oid: int, fmt: str, out_dir: Path) -> Path:
    """ISA-Tab (.zip) / AnIML 0.90 (.xml) 元数据交换导出。"""
    std = src_import("isa_export")
    title = _safe(f"ELN2-{owner}-{oid}", "export")
    if fmt == "isa":
        path = _unique_path(out_dir, title, ".isa.zip")
        try:
            with open_store(write=False) as (st, _):
                std.write_isa_zip(st, owner, oid, str(path))
        except ValueError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(404, str(exc))
        except Exception as exc:                      # noqa: BLE001
            path.unlink(missing_ok=True)
            raise HTTPException(500, f"ISA-Tab 导出失败：{exc}")
        return path
    # animl
    path = _unique_path(out_dir, title, ".animl.xml")
    try:
        with open_store(write=False) as (st, _):
            text = std.animl_xml(st, owner, oid)
        path.write_text(text, "utf-8")
    except ValueError as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(404, str(exc))
    except Exception as exc:                      # noqa: BLE001
        path.unlink(missing_ok=True)
        raise HTTPException(500, f"AnIML 导出失败：{exc}")
    return path


@router.post("/save")
def save_export(p: SaveIn) -> dict:
    """生成文件到 exports/ 并返回路径（绕开浏览器下载，桌面壳专用更稳）。"""
    fmt = p.fmt.lower()
    out_dir = exports_dir()
    if fmt == "eln":
        path = _save_eln(p.collection, p.ids, out_dir)
    else:
        if p.oid is None:
            raise HTTPException(400, "单条导出需要 oid")
        owner = "sample" if (p.kind or "").startswith("sample") else "reaction"
        if fmt in ("isa", "animl"):
            path = _save_standard(owner, p.oid, fmt, out_dir)
        else:
            path = _save_record(owner, p.oid, fmt, out_dir)
    enforce_export_quota(path)
    return {"ok": True, "filename": path.name,
            "path": str(path), "size": path.stat().st_size}


@router.post("/open-folder")
def open_exports_folder(request: Request) -> dict:
    """在系统文件管理器里打开 exports/ 目录（账户模式下仅管理员）。"""
    from . import auth
    from .config import auth_on
    if auth_on() and not auth.is_admin(
            auth.session_user(request.cookies.get(auth.COOKIE))):
        raise HTTPException(403, "只有管理员能打开导出目录")
    folder = exports_dir()
    try:
        os.startfile(str(folder))                 # noqa: S606  Windows 资源管理器
    except Exception as exc:                      # noqa: BLE001
        raise HTTPException(500, f"打开文件夹失败：{exc}")
    return {"ok": True, "path": str(folder)}
