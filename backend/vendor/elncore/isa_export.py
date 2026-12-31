# -*- coding: utf-8 -*-
"""ISA-Tab 与 AnIML 0.90 元数据交换导出（2026-12-29）。

导出内容为实验元数据最小包：
  * ISA-Tab：i_Investigation.txt / s_Study.txt / a_Assay.txt（制表符分隔）
  * AnIML 0.90 Core XML：SampleSet + ExperimentStepSet（不含仪器原始数据与 Technique 定义）
"""
from __future__ import annotations

import csv
import datetime
import io
import zipfile
from xml.etree import ElementTree as ET

import reaction_roles
import store_tags


def _tsv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    for row in rows:
        w.writerow(["" if x is None else str(x) for x in row])
    return buf.getvalue()


def _s(v) -> str:
    return "" if v is None else str(v)


def isa_tab_files(store, kind: str, oid: int) -> dict[str, str]:
    """生成 ISA-Tab 三张表的文件名 → TSV 文本。"""
    rec = store.sample(oid) if kind == "sample" else store.reaction(oid)
    if rec is None:
        raise ValueError("记录不存在")
    today = datetime.date.today().isoformat()
    prefix = f"ELN2-{kind.upper()}-{oid}"
    study = f"{prefix}-STUDY"
    assay = f"{prefix}-ASSAY"
    title = _s(rec["name"]) if kind == "sample" else _s(rec["title"])
    title = title or f"ELN2 {kind} {oid}"
    tags_text = store_tags.tag_text(rec["tags"] if "tags" in rec.keys() else "")

    inv = [
        ["ONTOLOGY SOURCE REFERENCE"],
        ["Term Source Name", ""], ["Term Source URI", ""], ["Term Source Version", ""],
        [""],
        ["INVESTIGATION IDENTIFIER", f"{prefix}-INV"],
        ["INVESTIGATION TITLE", title],
        ["INVESTIGATION DESCRIPTION", "ISA-Tab metadata exported from ELN 2.0"],
        ["INVESTIGATION SUBMISSION DATE", today],
        ["INVESTIGATION PUBLIC RELEASE DATE", ""],
        ["INVESTIGATION CONTACTS", ""],
        [""],
        ["STUDY IDENTIFIER", study],
        ["STUDY TITLE", title],
        ["STUDY DESCRIPTION", f"ELN 2.0 {kind} record #{oid}"],
        ["STUDY SUBMISSION DATE", today],
        ["STUDY PUBLIC RELEASE DATE", ""],
        ["STUDY DESIGN DESCRIPTOR", ""],
        ["STUDY PUBLICATIONS", ""],
        ["STUDY FACTORS", ""],
        ["STUDY ASSAYS", assay],
        ["STUDY PROTOCOLS", ""],
        ["STUDY CONTACTS", ""],
    ]

    sample_head = [
        "STUDY IDENTIFIER", "STUDY TITLE", "Sample Name", "Source Name",
        "Characteristics[Chemical Name]", "Characteristics[SMILES]",
        "Characteristics[InChIKey]", "Characteristics[CAS]",
        "Characteristics[Formula]", "Characteristics[MW]",
        "Characteristics[Role]", "Characteristics[CASREACT Role]",
        "Characteristics[Classification]", "Characteristics[GHS Signal]",
        "Characteristics[H Statements]", "Characteristics[ICH Q3C Solvent Class]",
        "Protocol REF", "Sample Type",
    ]
    study_rows = [sample_head]
    assay_rows = [[
        "STUDY IDENTIFIER", "Sample Name", "Protocol REF", "Assay Name",
        "Parameter Value[Conditions]", "Parameter Value[RXNO Class]",
        "Parameter Value[Reaction Type]", "Parameter Value[Setup]",
        "Parameter Value[Workups]", "Parameter Value[Outcomes]",
        "Parameter Value[Yield %]", "Parameter Value[Amount]", "Parameter Value[Unit]",
        "Parameter Value[Tags]",
    ]]

    def add_row(name: str, s_row: dict, a_extra: list[str]):
        study_rows.append([
            study, title, name, name,
            _s(s_row.get("name")), _s(s_row.get("smiles")),
            _s(s_row.get("inchikey")), _s(s_row.get("cas")),
            _s(s_row.get("formula")), _s(s_row.get("mw")),
            _s(s_row.get("role")), _s(s_row.get("casreact_code")),
            _s(s_row.get("classification")), _s(s_row.get("ghs_signal")),
            _s(s_row.get("ghs_codes")), _s(s_row.get("ich_solvent_class")),
            "ELN2 protocol", "chemical substance",
        ])
        assay_rows.append([study, name, "ELN2 protocol", assay] + a_extra)

    if kind == "sample":
        # a_ 表也带 9 个 Parameter Value 列：sample 没有反应条件，
        # 前 7 列留空，只填药剂自身的用量 / 单位，保证每行列数与表头一致。
        add_row(_s(rec["name"]) or f"sample-{oid}", dict(rec),
                [""] * 7 + [_s(rec["amount"]), _s(rec["unit"]), tags_text])
    else:
        # 前 7 列是反应级参数（条件 / RXNO / 装置 / 后处理 / 结果 / 产率），
        # 每行再补本组分的用量、单位 → 共 9 列，与 assay 表头对齐。
        reaction_params = [
            _s(rec["conditions"]),
            _s(rec["reaction_type_class"] if "reaction_type_class" in rec.keys() else ""),
            _s(rec["reaction_type"] if "reaction_type" in rec.keys() else ""),
            _s(rec["setup"] if "setup" in rec.keys() else ""),
            _s(rec["workups"] if "workups" in rec.keys() else ""),
            _s(rec["outcomes"] if "outcomes" in rec.keys() else ""),
            _s(rec["yield_pct"]),
        ]
        for i, c in enumerate(store.components(oid), start=1):
            d = dict(c)
            name = _s(d.get("s_name") or d.get("label")) or f"component-{i}"
            roles = [d["role"]] if d.get("role") else []
            funcs = reaction_roles.split_tags(d.get("functions")) if d.get("functions") else []
            add_row(name, {
                # SMILES 列只写真实结构；没有关联药剂/结构就留空，
                # 不能拿自由文本 label（如 DCM、中文试剂名）冒充 SMILES。
                "name": name, "smiles": d.get("s_smiles") or "",
                "inchikey": d.get("s_inchikey"), "cas": d.get("s_cas"),
                "formula": d.get("s_formula"), "mw": d.get("s_mw") or d.get("mw"),
                "role": d.get("role"),
                "casreact_code": reaction_roles.casreact_code(d.get("role")),
                "classification": " / ".join(roles + funcs),
                "ghs_signal": d.get("s_ghs_signal"),
                "ghs_codes": d.get("s_ghs_codes"),
                "ich_solvent_class": d.get("s_ich_solvent_class"),
            }, reaction_params + [_s(d.get("amount")), _s(d.get("unit")), tags_text])
    return {
        "i_Investigation.txt": _tsv(inv),
        f"s_{study}.txt": _tsv(study_rows),
        f"a_{assay}.txt": _tsv(assay_rows),
    }


def write_isa_zip(store, kind: str, oid: int, path: str) -> int:
    files = isa_tab_files(store, kind, oid)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, text.encode("utf-8"))
    return len(files)


def _param(parent, name: str, value, ptype: str = "String"):
    if value in (None, ""):
        return
    p = ET.SubElement(parent, "Parameter", {"name": name, "parameterType": ptype})
    ET.SubElement(p, "S").text = str(value)


def animl_xml(store, kind: str, oid: int) -> str:
    """生成 AnIML 0.90 Core 最小 XML（元数据，不含仪器原始数据 / Technique 定义）。"""
    rec = store.sample(oid) if kind == "sample" else store.reaction(oid)
    if rec is None:
        raise ValueError("记录不存在")
    ns = "urn:org:astm:animl:schema:core:draft:0.90"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}AnIML", {"version": "0.90"})
    ss = ET.SubElement(root, f"{{{ns}}}SampleSet")
    steps = ET.SubElement(root, f"{{{ns}}}ExperimentStepSet")

    title = _s(rec["name"]) if kind == "sample" else _s(rec["title"])
    title = title or f"ELN2 {kind} {oid}"
    tags_text = store_tags.tag_text(rec["tags"] if "tags" in rec.keys() else "")

    def add_sample(sid: str, name: str, props: list[tuple[str, object]]):
        smp = ET.SubElement(ss, f"{{{ns}}}Sample", {"id": sid, "name": name})
        cat = ET.SubElement(smp, f"{{{ns}}}Category", {"name": "Description"})
        for k, v in props:
            _param(cat, k, v)

    if kind == "sample":
        add_sample("S1", title, [
            ("CAS", rec["cas"]), ("SMILES", rec["smiles"]),
            ("InChIKey", rec["inchikey"] if "inchikey" in rec.keys() else ""),
            ("Formula", rec["formula"]), ("MW", rec["mw"]),
            ("Category Code", rec["category_code"] if "category_code" in rec.keys() else ""),
            ("GHS Signal", rec["ghs_signal"] if "ghs_signal" in rec.keys() else ""),
            ("H Statements", rec["ghs_codes"] if "ghs_codes" in rec.keys() else ""),
            ("ICH Q3C Solvent Class", rec["ich_solvent_class"] if "ich_solvent_class" in rec.keys() else ""),
            ("Tags", tags_text),
            ("Note", rec["note"]),
        ])
        step = ET.SubElement(steps, f"{{{ns}}}ExperimentStep",
                             {"name": "ELN2 sample record", "experimentStepID": "E1"})
        ET.SubElement(step, f"{{{ns}}}SampleReference",
                      {"referenceID": "S1", "role": "Sample", "samplePurpose": "consumed"})
    else:
        comps = [dict(c) for c in store.components(oid)]
        for i, c in enumerate(comps, start=1):
            sid = f"S{i}"
            name = _s(c.get("s_name") or c.get("label")) or f"component-{i}"
            add_sample(sid, name, [
                ("Role", c.get("role")),
                ("CASREACT Role", reaction_roles.casreact_code(c.get("role"))),
                # 同 ISA：无结构就留空，不把自由文本名称写进 SMILES
                ("SMILES", c.get("s_smiles") or ""),
                ("CAS", c.get("s_cas")), ("Formula", c.get("s_formula")),
                ("MW", c.get("s_mw") or c.get("mw")),
                ("Amount", c.get("amount")), ("Unit", c.get("unit")),
                ("Equivalents", c.get("equivalents")),
                ("Impurity Class", c.get("impurity_class")),
            ])
        step = ET.SubElement(steps, f"{{{ns}}}ExperimentStep",
                             {"name": title, "experimentStepID": "E1"})
        for i, c in enumerate(comps, start=1):
            ET.SubElement(step, f"{{{ns}}}SampleReference", {
                "referenceID": f"S{i}",
                "role": _s(c.get("role")),
                "samplePurpose": "produced" if c.get("role") in reaction_roles.OUTPUT_ROLES else "consumed",
            })
        cat = ET.SubElement(step, f"{{{ns}}}Category", {"name": "ELN2 Reaction Metadata"})
        for k, v in [
            ("Conditions", rec["conditions"]),
            ("RXNO Class", rec["reaction_type_class"] if "reaction_type_class" in rec.keys() else ""),
            ("Reaction Type", rec["reaction_type"] if "reaction_type" in rec.keys() else ""),
            ("Setup", rec["setup"] if "setup" in rec.keys() else ""),
            ("Workups", rec["workups"] if "workups" in rec.keys() else ""),
            ("Outcomes", rec["outcomes"] if "outcomes" in rec.keys() else ""),
            ("Tags", tags_text),
            ("Yield %", rec["yield_pct"]), ("Procedure", rec["procedure"]),
        ]:
            _param(cat, k, v)

    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        root, encoding="unicode") + "\n"
