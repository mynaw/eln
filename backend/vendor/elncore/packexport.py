# -*- coding: utf-8 -*-
"""把记录打包成两种「程序没了也读得开」的格式：

- **Markdown 包（zip）**：每条记录一个 .md + YAML frontmatter，配结构图 PNG、
  molfile、组成表 CSV、附件副本——Obsidian / Typora / 记事本都能直接看。
- **.eln 包（zip）**：RO-Crate 1.1 规范（ELN Consortium 的跨 ELN 交换格式，
  eLabFTW 等开源 ELN 互相认）：根目录 ro-crate-metadata.json 描述所有实体，
  记录作为 Dataset 实体挂进 @graph。

两个 builder 都不依赖 GUI。附件从磁盘读，读不到的跳过并在包里记 missing.txt。
"""
from __future__ import annotations

import csv
import datetime
import io
import json
import os
import zipfile
from pathlib import Path

import anomer
import blocktext
import chem
import reaction_roles
import recexport
import stoich
import store_schema
import store_tags

APP_NAME = "ELN 电子实验记录"
RO_CRATE_CONTEXT = "https://w3id.org/ro/crate/1.1/context"
RO_CRATE_SPEC = "https://w3id.org/ro/crate/1.1"
ELN_SPEC_URL = "https://github.com/TheELNConsortium/eln-schema"


# ---------------------------------------------------------------- 采集

def _s(v):
    return "" if v is None else str(v)


def _flag(v) -> bool:
    """布尔列稳健转 bool：旧导入可能留下 “是/否/0/1” 这类文本。"""
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y", "是", "有", "on")
    return bool(v)


def gather(store, owner_type: str, oid: int) -> dict | None:
    """一条记录的完整打包素材（文件都在内存里）。"""
    row = store.sample(oid) if owner_type == "sample" else store.reaction(oid)
    if row is None:
        return None
    p = {"owner_type": owner_type,
         "kind": "样品" if owner_type == "sample" else "反应",
         "id": oid,
         "title": "",
         "created": _s(row["created"]),
         "meta": {},
         "blocks": [],
         "files": {}}

    def addfile(name, data):
        p["files"][name] = data

    if owner_type == "sample":
        p["title"] = _s(row["name"]) or f"药剂 {oid}"
        p["meta"] = {"type": "sample", "id": oid, "name": _s(row["name"]),
                     "code": _s(row["code"]), "cas": _s(row["cas"]),
                     "formula": _s(row["formula"]),
                     "mw": _s(row["mw"]), "smiles": _s(row["smiles"]),
                     "amount": _s(row["amount"]), "unit": _s(row["unit"]),
                     "purity": _s(row["purity"]), "state": _s(row["state"]),
                     "location": _s(row["location"]), "note": _s(row["note"]),
                     "created": p["created"], "updated": _s(row["updated"]),
                     "kind": "样品", "app": APP_NAME,
                     "category_code": _s(row["category_code"] if "category_code" in row.keys() else ""),
                     "ghs_signal": _s(row["ghs_signal"] if "ghs_signal" in row.keys() else ""),
                     "ghs_codes": _s(row["ghs_codes"] if "ghs_codes" in row.keys() else ""),
                     "hazard_list_no": _s(row["hazard_list_no"] if "hazard_list_no" in row.keys() else ""),
                     "inchikey": _s(row["inchikey"] if "inchikey" in row.keys() else ""),
                     "ich_solvent_class": _s(row["ich_solvent_class"] if "ich_solvent_class" in row.keys() else ""),
                     "gmp_starting_material": _flag(row["gmp_starting_material"]) if "gmp_starting_material" in row.keys() else False}
        try:
            anomer_text = anomer.describe(row)      # 手动 α/β 优先，否则结构推定
        except Exception:                           # noqa: BLE001
            anomer_text = ""
        if anomer_text:
            p["meta"]["anomer"] = anomer_text
        mol = _s(row["molfile"])
        if mol:
            addfile("structure.mol", mol)
        m = chem.mol_from_record(row)
        img = chem.render(m, recexport.IMG_W, recexport.IMG_H)
        if img is not None:
            addfile("structure.png", rec_png(img))
            svg = chem.render_svg(m, recexport.IMG_W, recexport.IMG_H)
            if svg:
                addfile("structure.svg", svg)
        comps = None
    else:
        p["title"] = _s(row["title"]) or f"反应 {oid}"
        p["meta"] = {"type": "reaction", "id": oid, "title": _s(row["title"]),
                     "code": _s(row["code"]), "conditions": _s(row["conditions"]),
                     "yield_pct": _s(row["yield_pct"]), "note": _s(row["note"]),
                     "procedure": _s(row["procedure"]),
                     "created": p["created"], "updated": _s(row["updated"]),
                     "kind": "反应", "app": APP_NAME,
                     "rxno_class": _s(row["reaction_type_class"] if "reaction_type_class" in row.keys() else ""),
                     "reaction_type": _s(row["reaction_type"] if "reaction_type" in row.keys() else ""),
                     "setup": _s(row["setup"] if "setup" in row.keys() else ""),
                     "workups": _s(row["workups"] if "workups" in row.keys() else ""),
                     "outcomes": _s(row["outcomes"] if "outcomes" in row.keys() else "")}
        comps = [dict(r) for r in store.components(oid)]
        # store.drawings() 返回 sqlite3.Row，没有 .get()；先转 dict 再用 .get。
        for i, d in enumerate((dict(r) for r in store.drawings("reaction", oid)), start=1):
            addfile(f"drawing-{i}.json", _s(d["data"]))
            if d.get("ket"):
                addfile(f"drawing-{i}.ket", _s(d["ket"]))
            if d.get("svg"):
                svg_text = _s(d["svg"])
                if d.get("ket"):
                    try:
                        import ketcher_svg
                        svg_text = ketcher_svg.repair_ketcher_svg(svg_text, _s(d["ket"]))
                    except Exception:           # noqa: BLE001 —— 修不了保留原图
                        pass
                addfile(f"drawing-{i}.svg", svg_text)
            if d["smiles"]:
                addfile(f"drawing-{i}.smiles", _s(d["smiles"]))
        # 反应式拼图（PNG + 矢量 SVG）
        img = _reaction_image(store, oid)
        if img is not None:
            addfile("scheme.png", rec_png(img))
        svg = recexport._reaction_svg(store, oid)
        if svg:
            addfile("scheme.svg", svg)

    # 组成表
    if comps:
        rows = []
        for c in comps:
            mmol = stoich.row_mmol(c)
            rows.append([c.get("role") or "",
                         reaction_roles.comp_name(c),
                         recexport._g(stoich.effective_mw(c)),
                         "" if c["amount"] is None else
                         recexport._amt(c["amount"], c["unit"]),
                         "" if mmol is None else f"{mmol:.2f}",
                         "" if c["equivalents"] is None else recexport._g(c["equivalents"]),
                         "" if c["actual"] is None else recexport._g(c["actual"])])
        # CSV 防公式注入：Excel 会把以 = + - @ 开头的单元格当公式执行。
        # 仅对 CSV 副本做前置单引号；Markdown 表格仍用原始值。
        def _csv_safe(v):
            s = _s(v)
            return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["role", "name", "mw", "amount", "mmol", "equivalents", "actual_g"])
        w.writerows([[_csv_safe(x) for x in r] for r in rows])
        addfile("composition.csv", buf.getvalue())
        p["comps"] = rows
        p["summary"] = stoich.summary_text(comps) or ""
    else:
        p["comps"] = None
        p["summary"] = ""

    # 标签只在有值时进入 meta：无标签记录不产生空的 tags 字段
    _tags_text = store_tags.tag_text(row["tags"] if "tags" in row.keys() else "")
    if _tags_text:
        p["meta"]["tags"] = _tags_text

    # 附件
    atts = store.attachments(owner_type, oid)
    missing = []
    for a in atts:
        src = store.resolve_attachment_path(_s(a["path"])) if _s(a["path"]) else ""
        if src and os.path.exists(src):
            # 包里镜像磁盘上的「集合/反应/」层级；外部链接的附件退回文件名
            try:
                rel = os.path.relpath(src, store.attach_dir)
                if rel.startswith(".."):
                    rel = os.path.basename(src)
            except ValueError:                     # 跨盘符
                rel = os.path.basename(src)
            try:
                # 只存文件引用，写 zip 时再流式读入：大附件/大库不再整包进内存。
                addfile(f"attachments/{rel.replace(os.sep, '/')}", Path(src))
            except OSError:
                missing.append(_s(a["title"]) or os.path.basename(src))
        elif src:
            missing.append(_s(a["title"]) or os.path.basename(src))
    if missing:
        addfile("attachments/_missing.txt",
                "以下附件在磁盘上找不到，没有进包：\n" + "\n".join(missing))

    # 笔记块
    p["blocks"] = [dict(b) for b in store.blocks(owner_type, oid)]
    return p


def _reaction_image(store, rid: int):
    """反应式拼图——直接复用 recexport 的实现，避免两处箭头参数走样。"""
    return recexport._reaction_image(store, rid)


def rec_png(img) -> bytes:
    """RGBA 贴白底存 PNG 字节。"""
    from PIL import Image
    bg = Image.new("RGB", img.size, (255, 255, 255))
    bg.paste(img, mask=img.split()[-1] if img.mode == "RGBA" else None)
    buf = io.BytesIO()
    bg.save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- Markdown

def _yaml_str(v) -> str:
    s = _s(v)
    if s == "" or any(ch in s for ch in ":#{}[]&*!|>'\"%@`,\n") or s != s.strip():
        return json.dumps(s, ensure_ascii=False)
    return s


def record_markdown(p: dict) -> str:
    """frontmatter + 正文。"""
    fm = ["---"]
    for k, v in p["meta"].items():
        fm.append(f"{k}: {_yaml_str(v)}")
    fm.append("---")
    out = ["\n".join(fm), "", f"# {p['title']}", ""]

    def body(*lines):
        out.extend(lines)

    pairs = [(k, v) for k, v in p["meta"].items()
             if k not in ("type", "id", "kind", "app", "created", "updated", "note")
             and _s(v)]
    if pairs:
        body("| 字段 | 值 |")
        body("|---|---|")
        for k, v in pairs:
            body(f"| {k} | {_s(v).replace(chr(10), ' / ')} |")
        body("")

    img = ("scheme.png" if p["kind"] == "反应" else "structure.png")
    if img in p["files"]:
        body(f"![{p['title']}]({img})")
        if p["meta"].get("anomer"):
            body("", f"端基构型：{p['meta']['anomer']}")
        body("")

    if p["comps"]:
        body("## 组成", "")
        body("| 角色 | 物质 | 摩尔质量 | 用量 | 摩尔量 | 当量 | 实测/g |")
        body("|---|---|---|---|---|---|")
        for r in p["comps"]:
            body("| " + " | ".join(_s(x) or "—" for x in r) + " |")
        if p["summary"]:
            body("", f"> {p['summary']}")
        body("")

    if p["meta"].get("procedure"):
        body("## 操作摘要", "", _s(p["meta"]["procedure"]), "")

    blocks = p["blocks"]
    if blocks:
        body("## 笔记", "")
        for b in blocks:
            try:
                kind = b.get("kind") or "text"
                v = blocktext.view(kind, b.get("content"))
            except Exception:                  # noqa: BLE001
                continue
            try:
                position = int(b.get("position", 0)) + 1
            except (TypeError, ValueError):
                position = 1
            body(f"### 块 {position}（{blocktext.as_text(b.get('kind'))}）", "")
            _ts = store_schema.fmt_ts(_s(b.get("created")))
            if _ts:
                body(f"创建 {_ts}", "")
            k = v["kind"]
            if k == "text":
                body(_s(v["text"]), "")
            elif k == "step":
                body(f"- [ {'x' if v['done'] else ' '} ] "
                     f"**{_s(v['title'])}**"
                     + (f"（{_s(v['time'])}）" if v["time"] else ""), "",
                     _s(v["body"]), "")
            elif k == "chem":
                body(f"`{_s(v['smiles'])}`"
                     + (f" — {_s(v['caption'])}" if v["caption"] else ""), "")
            elif k == "table":
                cols = v["cols"]
                if cols:
                    body("| " + " | ".join(map(_s, cols)) + " |")
                    body("|" + "---|" * len(cols))
                    for row in v["rows"]:
                        body("| " + " | ".join(_s(x) for x in row) + " |")
                    body("")
            elif k == "calc":
                body("```", _s(v["expr"]), "```", "")
                if v["note"]:
                    body(_s(v["note"]), "")
    # 备注固定在最后（笔记之后、导出标记之前）
    if p["meta"].get("note"):
        body("## 备注", "", _s(p["meta"]["note"]), "")
    body("", "---", f"*导出于 {datetime.datetime.now().astimezone().isoformat(timespec='minutes')} · {APP_NAME}*")
    return "\n".join(out)


def _safe_name(s: str) -> str:
    out = "".join(ch if ch not in '\\/:*?"<>|' else "_" for ch in _s(s)).strip()
    if out in (".", "..") or not out.rstrip(". "):
        out = ""
    return out or "记录"


def write_markdown_zip(packages: list[dict], path: str, root: str = "ELN-Markdown"):
    """packages: gather() 的结果列表 → 一个 zip，每条记录一个 .md + 素材。"""
    used = set()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in packages:
            base = f"{p['created'][:10] or 'undated'}-{_safe_name(p['title'])}"
            name, i = base, 2
            while f"{name}.md" in used:
                name = f"{base}-{i}"
                i += 1
            z.writestr(f"{root}/{name}.md", record_markdown(p))
            used.add(f"{name}.md")
            for rel, data in p["files"].items():
                arc = f"{root}/{name}-assets/{rel}"
                if isinstance(data, Path):          # 附件引用：流式写入，不占内存
                    z.write(str(data), arc)
                else:
                    z.writestr(arc, data)
    return path


# ---------------------------------------------------------------- .eln (RO-Crate)

def _eln_entity(eid: str, etype, **props) -> dict:
    e = {"@id": eid, "@type": etype}
    e.update(props)
    return e


def _eln_part_of(graph_root_parts, dir_name: str) -> dict:
    return {"@id": dir_name}


def write_eln_zip(packages: list[dict], path: str, root: str = "") -> str:
    """RO-Crate 1.1 的 .eln 包。

    root: 包内根目录名（eLabFTW 习惯用实验标题）。空 = 用默认名。
    """
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    root = _safe_name(root) or "ELN-export"
    graph = [
        _eln_entity("ro-crate-metadata.json", "CreativeWork",
                    about={"@id": "./"},
                    conformsTo=[{"@id": RO_CRATE_SPEC}, {"@id": ELN_SPEC_URL}]),
        _eln_entity("./", "Dataset",
                    name=root,
                    description=f"导出自 {APP_NAME}，{len(packages)} 条记录",
                    datePublished=now,
                    license="https://creativecommons.org/licenses/by-nc/4.0/",
                    hasPart=[]),
    ]
    parts = graph[1]["hasPart"]
    used = set()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in packages:
            rec_dir = f"records/{p['owner_type']}-{p['id']}-{_safe_name(p['title'])[:40]}"
            i = 2
            base = rec_dir
            while rec_dir in used:
                rec_dir = f"{base}-{i}"
                i += 1
            used.add(rec_dir)
            rec_files = [f"{rec_dir}/record.json", f"{rec_dir}/record.md"]
            z.writestr(f"{root}/{rec_dir}/record.json",
                       json.dumps({"meta": p["meta"], "components": p["comps"],
                                   "blocks": p["blocks"],
                                   "summary": p["summary"]},
                                  ensure_ascii=False, indent=1))
            z.writestr(f"{root}/{rec_dir}/record.md", record_markdown(p))
            for rel, data in p["files"].items():
                rel = rel.replace("\\", "/")
                arc = f"{root}/{rec_dir}/{rel}"
                if isinstance(data, Path):
                    z.write(str(data), arc)
                else:
                    z.writestr(arc, data)
                rec_files.append(f"{rec_dir}/{rel}")
            ent_props = dict(
                name=p["title"],
                description=_s(p["meta"].get("note") or
                               p["meta"].get("smiles") or
                               p["meta"].get("conditions")),
                dateCreated=p["created"] or now,
                additionalType=p["kind"],
                identifier=f"{p['owner_type']}:{p['id']}",
                hasPart=[{"@id": f} for f in rec_files])
            if _s(p["meta"].get("tags")):
                ent_props["keywords"] = _s(p["meta"]["tags"])
            ent = _eln_entity(rec_dir + "/", "Dataset", **ent_props)
            graph.append(ent)
            parts.append({"@id": rec_dir + "/"})
        # 说明文件
        z.writestr(f"{root}/README.txt",
                   f"{APP_NAME} 导出的 .eln（RO-Crate 1.1）包\n"
                   f"导出时间：{now}\n记录数：{len(packages)}\n\n"
                   "ro-crate-metadata.json 是包清单；records/ 下每条记录一个目录，\n"
                   "record.json 是结构化数据（字段 / 组成 / 笔记块），record.md 是人可读版。\n"
                   "附件在各自记录目录的 attachments/ 下。\n")
        z.writestr(f"{root}/ro-crate-metadata.json",
                   json.dumps({"@context": RO_CRATE_CONTEXT, "@graph": graph},
                              ensure_ascii=False, indent=1))
    return path


# ---------------------------------------------------------------- 便捷入口

def gather_many(store, owner_type: str, oids) -> list[dict]:
    out = []
    for oid in oids:
        p = gather(store, owner_type, oid)
        if p:
            out.append(p)
    return out


def collection_ids(store, coll_id: int) -> dict:
    """按集合类型返回应导出的记录 id（双库：药剂库/反应库互不隶属）。

    * 药剂库：只导出归属该库的药剂，不带反应；
    * 反应库：导出库内反应 + 这些反应组分真正关联的药剂（跨所有药剂库）。
    """
    row = store.one("SELECT kind FROM collections WHERE id=?", (coll_id,))
    kind = row["kind"] if row else "reaction"
    if kind == "sample":
        return {
            "sample": [r["id"] for r in store.q(
                "SELECT id FROM samples WHERE collection_id=? ORDER BY id", (coll_id,))],
            "reaction": [],
        }
    return {
        "sample": [r["id"] for r in store.q(
            "SELECT DISTINCT s.id FROM samples s "
            "JOIN reaction_components rc ON rc.sample_id=s.id "
            "JOIN reactions r ON r.id=rc.reaction_id "
            "WHERE r.collection_id=? ORDER BY s.id", (coll_id,))],
        "reaction": [r["id"] for r in store.q(
            "SELECT id FROM reactions WHERE collection_id=? ORDER BY id", (coll_id,))],
    }


def export_md_zip(store, path: str, coll_id: int | None = None,
                  owner_type: str | None = None, oid: int | None = None) -> int:
    """单条记录或整个集合 → Markdown zip。返回打包条数。"""
    pkgs: list[dict] = []
    if oid is not None:
        p = gather(store, owner_type, oid)
        if p:
            pkgs = [p]
    else:
        ids = collection_ids(store, coll_id) if coll_id else {
            "sample": [r["id"] for r in store.q("SELECT id FROM samples")],
            "reaction": [r["id"] for r in store.q("SELECT id FROM reactions")]}
        pkgs = gather_many(store, "sample", ids["sample"]) + \
            gather_many(store, "reaction", ids["reaction"])
    if not pkgs:
        return 0
    write_markdown_zip(pkgs, path)
    return len(pkgs)


def export_eln_zip(store, path: str, coll_id: int | None = None,
                   owner_type: str | None = None, oid: int | None = None,
                   root_name: str = "",
                   reaction_ids: list[int] | None = None) -> int:
    """单条记录 / 指定若干反应 / 整库（不传 coll_id/oid）→ .eln zip。返回打包条数。

    reaction_ids 非空时只打包这些反应，以及它们组分实际关联的药剂（跨所有药剂库）；
    与「按反应库导出」口径一致，方便列表多选后只导出勾选的实验。
    """
    if oid is not None:
        p = gather(store, owner_type, oid)
        pkgs = [p] if p else []
    elif reaction_ids is not None:
        wanted: list[int] = []
        for raw in reaction_ids:
            try:
                rid = int(raw)
            except (TypeError, ValueError):
                continue
            if rid not in wanted:
                wanted.append(rid)
        if len(wanted) > 2000:
            raise ValueError("一次最多选择 2000 条反应导出 .eln")
        if not wanted:
            return 0
        marks = ",".join("?" for _ in wanted)
        rows = store.q(f"SELECT id FROM reactions WHERE id IN ({marks})", tuple(wanted))
        order = {rid: i for i, rid in enumerate(wanted)}
        rid_list = sorted((r["id"] for r in rows), key=lambda x: order.get(x, 999))
        sample_list = [r["id"] for r in store.q(
            "SELECT DISTINCT s.id FROM samples s "
            "JOIN reaction_components rc ON rc.sample_id=s.id "
            f"WHERE rc.reaction_id IN ({marks}) ORDER BY s.id", tuple(wanted))]
        pkgs = gather_many(store, "sample", sample_list) + \
            gather_many(store, "reaction", rid_list)
    else:
        if coll_id:
            ids = collection_ids(store, coll_id)
        else:
            ids = {"sample": [r["id"] for r in store.q("SELECT id FROM samples")],
                   "reaction": [r["id"] for r in store.q("SELECT id FROM reactions")]}
        pkgs = gather_many(store, "sample", ids["sample"]) + \
            gather_many(store, "reaction", ids["reaction"])
    if not pkgs:
        return 0
    root_name = root_name or (f"ELN-{coll_id or 'all'}-"
                              f"{datetime.datetime.now():%Y%m%d-%H%M}")
    write_eln_zip(pkgs, path, root_name)
    return len(pkgs)
