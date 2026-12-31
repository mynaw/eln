# -*- coding: utf-8 -*-
"""通用药剂库导入解析（2026-12-19）。

支持的库格式（按扩展名识别）：
    .sdf / .sd / .mol            RDKit 结构文件（复用 chem.read_sdf）
    .smi / .smiles / .txt        SMILES 文本（每行 `SMILES [名称]`）
    .csv / .tsv                  表格（UTF-8 / GB18030 自动识别；中文/英文列名）
    .xlsx / .xlsm                Excel 第一个工作表（或指定 sheet）
    .json                        对象数组，或 {items/data/samples/records/...: [...]}
    .db / .sqlite / .sqlite3     SQLite 库（自动挑含 SMILES/名称 列的表，或指定 table）

解析后的每一行映射到 `samples` 表列名（见 SAMPLE_COLUMNS）；未识别的列会以
「列名：值」并入备注 note，避免丢信息。结构字段由调用方用 RDKit 补算。
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterator
from zipfile import BadZipFile

# 导入上限（库文件可比单次 SDF 大；仍限制防滥用）
LIBRARY_MAX_BYTES = 20 * 1024 * 1024
LIBRARY_MAX_RECORDS = 5000

SUPPORTED_EXTENSIONS = (
    ".sdf", ".sd", ".mol",
    ".smi", ".smiles", ".txt",
    ".csv", ".tsv",
    ".xlsx", ".xlsm",
    ".json",
    ".db", ".sqlite", ".sqlite3",
)

# samples 表可写的业务列（不含 id / collection_id / created / updated / locked）
SAMPLE_COLUMNS = (
    "code", "name", "name_en", "cas", "smiles", "molfile", "formula", "mw",
    "amount", "unit", "purity", "state", "location", "note", "roles",
    "supplier", "batch", "expiry_date", "storage_cond", "opened_date",
    "stock_min", "hazard", "sds_url", "hazard_class", "control_type",
    "filing_no", "dual_lock",
    "ghs_signal", "ghs_codes", "hazard_list_no", "category_code", "inchikey",
    "ich_solvent_class", "gmp_starting_material",
)

# 列名别名（比较时统一 normalize：小写、去括号内容、去空白/下划线/连字符/点/斜杠）
def _norm_header(text: Any) -> str:
    s = str(text or "").strip().lower()
    s = re.sub(r"[\(（].*?[\)）]", "", s)
    s = re.sub(r"[\s_\-./\\:：]+", "", s)
    return s


_ALIASES: dict[str, set[str]] = {
    "name": {"name", "名称", "品名", "药品名称", "药剂名称", "药剂名", "化合物", "化合物名",
             "化合物名称", "中文名", "compound", "compoundname",
             "chemical", "chemicalname", "drug", "drugname", "title", "中文名称"},
    "name_en": {"nameen", "英文名", "英文名称", "englishname", "english", "ename"},
    "code": {"code", "编号", "货号", "目录号", "产品编号", "产品号", "cat", "catno",
             "catalogno", "catalog", "catalognumber", "产品目录号"},
    "cas": {"cas", "cas号", "casno", "casnumber", "casregistrynumber", "cas登记号"},
    "smiles": {"smiles", "smile", "结构式", "smiles结构", "smiles式", "canonicalsmiles",
               "isomericsmiles", "canonicalsmile", "smiles字符串"},
    "molfile": {"molfile", "mol", "molblock", "mol文件", "mol结构"},
    "formula": {"formula", "分子式", "molecularformula", "化学式"},
    "mw": {"mw", "分子量", "分子质量", "molecularweight", "molweight", "molwt",
           "分子量mw", "相对分子质量"},
    "amount": {"amount", "存量", "用量", "数量", "库存量", "quantity", "qty", "库存数量"},
    "unit": {"unit", "单位"},
    "purity": {"purity", "纯度", "含量", "assay"},
    "state": {"state", "状态", "性状", "外观", "appearance"},
    "location": {"location", "位置", "存放位置", "储存位置", "存储位置", "库位", "货位",
                 "storagelocation", "place", "存放地点"},
    "note": {"note", "备注", "说明", "描述", "注释", "comments", "comment",
             "remark", "remarks", "notes"},
    "roles": {"roles", "角色", "用途", "标签", "role", "tags", "药剂角色"},
    "supplier": {"supplier", "供应商", "厂家", "生产厂家", "厂商", "vendor",
                 "manufacturer", "来源", "供货商"},
    "batch": {"batch", "批号", "批次", "lot", "lotno", "lotnumber"},
    "expiry_date": {"expirydate", "有效期", "失效日期", "到期日", "到期日期", "expiry",
                    "expiration", "expirationdate", "expdate", "有效日期"},
    "storage_cond": {"storagecond", "储存条件", "存储条件", "存放条件", "保存条件",
                     "storage", "storagecondition", "保存温度"},
    "opened_date": {"openeddate", "开封日期", "开瓶日期", "启用日期", "opened",
                    "opendate", "开封时间"},
    "stock_min": {"stockmin", "库存下限", "最低库存", "安全库存", "minstock", "stockminqty"},
    "hazard": {"hazard", "危险说明", "危险性", "危害", "危险特性", "hazardstatement",
               "hazardnote", "危险"},
    "sds_url": {"sdsurl", "sds", "sds链接", "msds", "msds链接", "sds链接地址"},
    "hazard_class": {"hazardclass", "危险类别", "危险品类别", "危害类别", "危险分类",
                     "hazardcategory"},
    "control_type": {"controltype", "管控类型", "管制类型", "管理类别", "管控类别",
                     "管控", "管制"},
    "filing_no": {"filingno", "登记号", "备案号", "登记证号", "filingnumber"},
    "dual_lock": {"duallock", "双人双锁", "双锁", "双人保管"},
    "ghs_signal": {"ghssignal", "信号词", "ghs信号词"},
    "ghs_codes": {"ghscodes", "h语句", "h代码", "hazardstatementcode", "危险性说明代码"},
    "hazard_list_no": {"hazardlistno", "危化品目录序号", "危险化学品目录序号", "目录序号"},
    "category_code": {"categorycode", "分类编码", "试剂分类编码", "gbt37885编码", "gb分类码"},
    "inchikey": {"inchikey"},
    "ich_solvent_class": {"ichsolventclass", "残留溶剂类别", "ichq3c类别", "溶剂分级"},
    "gmp_starting_material": {"gmpstartingmaterial", "gmp起点", "gmp起始物料"},
}
_ALIAS_INDEX: dict[str, str] = {}
for _col, _names in _ALIASES.items():
    for _n in _names:
        _ALIAS_INDEX[_norm_header(_n)] = _col
    _ALIAS_INDEX[_norm_header(_col)] = _col

# 这些列/表头是纯行号，无业务含义，不进备注
_SKIP_HEADERS = {"", "id", "序号", "index", "row", "rowno", "no", "number", "行号", "顺序"}

_SPEC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([a-zA-Zμµ%]+)\s*$")
_TRUE_WORDS = {"1", "true", "yes", "y", "是", "有", "双人双锁", "双锁", "on"}
_FALSE_WORDS = {"0", "false", "no", "n", "否", "无", "off"}


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            f = float(value)
        except (OverflowError, ValueError):
            return None
        return f if math.isfinite(f) else None
    s = str(value).strip().replace(",", "")
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        m = _SPEC_RE.match(s)
        if not m:
            return None
        try:
            f = float(m.group(1))
        except (OverflowError, ValueError):
            return None
    # inf/nan 写进 SQLite 后会让 FastAPI 的 JSONResponse 序列化整页 500；
    # 非有限数视为无效数值，不写入库。
    return f if math.isfinite(f) else None


def _parse_spec(value: str) -> tuple[float | None, str | None]:
    """把「25g」「500 mL」这类规格拆成 amount + unit。"""
    m = _SPEC_RE.match(value or "")
    if not m:
        return None, None
    return float(m.group(1)), m.group(2)


def _parse_bool_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(bool(value))
    s = _clean(value).lower()
    if s in _TRUE_WORDS:
        return 1
    if s in _FALSE_WORDS:
        return 0
    return None


def map_row(raw: dict, index: int) -> dict:
    """把原始行（已按列名映射）整理成 samples 可用的字典；空行/无意义行返回 {}。"""
    out: dict[str, Any] = {}
    extras: list[str] = []
    for key, value in raw.items():
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        col = _ALIAS_INDEX.get(_norm_header(key))
        if col is None:
            nk = _norm_header(key)
            if nk in _SKIP_HEADERS:
                continue
            text = _clean(value)
            if not text:
                continue
            if nk == "规格":
                amt, unit = _parse_spec(text)
                if amt is not None:
                    out.setdefault("amount", amt)
                    if unit:
                        out.setdefault("unit", unit)
                    continue
            extras.append(f"{str(key).strip()}：{text}")
            continue
        if col in ("amount", "mw"):
            num = _parse_number(value)
            if num is not None:
                out[col] = num
            elif col == "amount":
                amt, unit = _parse_spec(_clean(value))
                if amt is not None:
                    out["amount"] = amt
                    if unit:
                        out.setdefault("unit", unit)
            continue
        if col == "dual_lock":
            b = _parse_bool_int(value)
            if b is not None:
                out["dual_lock"] = b
            continue
        if col == "gmp_starting_material":
            # 与 dual_lock 同一套布尔解析：存 0/1 整数，不能存 “是/否”文本，
            # 否则前端 record.gmp_starting_material === 1 判假、编辑一次即被清零。
            b = _parse_bool_int(value)
            if b is not None:
                out["gmp_starting_material"] = b
            continue
        if col == "ich_solvent_class":
            # 与单条写接口共用词表校验，非法值整份导入返回 400（不写脏数据）
            from .service import src_import
            try:
                out["ich_solvent_class"] = src_import(
                    "chemical_standards").normalize_ich_solvent_class(_clean(value))
            except ValueError as exc:
                raise ValueError(f"第 {index} 行：{exc}") from exc
            continue
        text = _clean(value)
        if text:
            out[col] = text

    if extras:
        extra_text = "；".join(extras)
        out["note"] = (f"{out['note']}；{extra_text}" if out.get("note") else extra_text)

    if not any(out.get(k) for k in ("name", "name_en", "cas", "smiles", "molfile", "code")):
        return {}
    if not out.get("name"):
        out["name"] = (out.get("name_en") or out.get("cas") or out.get("code")
                       or (out.get("smiles") or "")[:40]
                       or f"导入药剂 {index}")
    return out


# ---------------------------------------------------------------- 各格式读取

def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _cell_value(value: Any) -> Any:
    """从 openpyxl 单元格（或普通标量）取原始值；返回 None 表示空。"""
    if value is None:
        return None
    v = getattr(value, "value", value)
    if v is None:
        return None
    if hasattr(v, "value"):          # 嵌套单元格对象（罕见）
        v = v.value
    return v


def _cell_nonempty(value: Any) -> bool:
    """判断单元格是否有值；不能用 `v not in (None, "")`，会触发
    openpyxl ReadOnlyCell.__eq__ 对 None 的 AttributeError。"""
    v = _cell_value(value)
    if v is None:
        return False
    s = str(v)
    return bool(s and s.strip())


def _rows_from_table(headers: list, data_rows: list[list]) -> list[dict]:
    headers = [_clean(_cell_value(h)) for h in headers]
    if not any(headers):
        return []
    out = []
    for values in data_rows:
        cells = [_cell_value(v) for v in list(values)]
        cells += [None] * (len(headers) - len(cells))
        row = {h: cells[i] for i, h in enumerate(headers) if h}
        if any(_cell_nonempty(v) for v in row.values()):
            out.append(row)
    return out


def _parse_smiles_text(text: str) -> list[dict]:
    rows: list[dict] = []
    first = True
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split(None, 1)
        token = parts[0]
        rest = parts[1].strip() if len(parts) > 1 else ""
        if first and token.lower() in ("smiles", "smile", "结构式"):
            first = False          # 跳过表头行
            continue
        first = False
        rows.append({"smiles": token, "name": rest})
    return rows


def _parse_csv(text: str, ext: str) -> list[dict]:
    sample = text[:4096]
    delimiter = "\t" if ext == ".tsv" else ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        pass
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[dict] = []
    headers: list[str] | None = None
    for record in reader:
        if not any(str(c).strip() for c in record):
            continue
        if headers is None:
            headers = record
            continue
        data = _rows_from_table(headers, [record])
        rows.extend(data)
    return rows


XLSX_MAX_ROWS = LIBRARY_MAX_RECORDS
XLSX_MAX_COLS = 200


def _parse_xlsx(path: Path, sheet: str | None) -> Iterator[dict]:
    try:
        import openpyxl
    except Exception as exc:                          # noqa: BLE001
        raise ValueError("缺少 openpyxl，无法读取 Excel：" + str(exc)) from exc
    try:
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except BadZipFile as exc:
        raise ValueError("Excel 文件损坏或不是有效的 .xlsx") from exc
    except Exception as exc:                          # noqa: BLE001
        raise ValueError("无法读取 Excel：" + str(exc)) from exc
    try:
        if sheet:
            if sheet not in wb.sheetnames:
                raise ValueError(f"工作表不存在：{sheet}（可用：{', '.join(wb.sheetnames)}）")
            ws = wb[sheet]
        else:
            ws = wb.active or wb[wb.sheetnames[0]]
        headers: list | None = None
        seen = 0
        for values in ws.iter_rows(max_row=XLSX_MAX_ROWS + 1,
                                   max_col=XLSX_MAX_COLS):
            if values is None or not any(_cell_nonempty(v) for v in values):
                continue
            if headers is None:
                headers = list(values)
                continue
            seen += 1
            if seen > LIBRARY_MAX_RECORDS:
                break                     # 达到上限即停止，不再读剩余行
            for row in _rows_from_table(headers, [list(values)]):
                yield row
    finally:
        wb.close()


def _parse_sqlite(path: Path, table: str | None) -> Iterator[dict]:
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.DatabaseError as exc:
        raise ValueError("不是有效的 SQLite 数据库：" + str(exc)) from exc
    try:
        try:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        except sqlite3.DatabaseError as exc:
            raise ValueError("不是有效的 SQLite 数据库：" + str(exc)) from exc
        if not tables:
            raise ValueError("SQLite 库里没有表")
        if table:
            if table not in tables:
                raise ValueError(f"表不存在：{table}（可用：{', '.join(tables)}）")
            chosen = table
        else:
            if len(tables) == 1:
                chosen = tables[0]
            else:
                best, best_score = tables[0], -1
                for t in tables:
                    cols = [r[1] for r in conn.execute(
                        'PRAGMA table_info("' + t.replace('"', '""') + '")')]
                    score = sum(1 for c in cols if _norm_header(c) in _ALIAS_INDEX)
                    if score > best_score:
                        best, best_score = t, score
                chosen = best
        try:
            cur = conn.execute('SELECT * FROM "' + chosen.replace('"', '""') + '"')
        except sqlite3.DatabaseError as exc:
            raise ValueError("读取 SQLite 表失败：" + str(exc)) from exc
        cols = [d[0] for d in cur.description or []]
        for rec in cur:
            yield dict(zip(cols, rec))
    finally:
        conn.close()


def load_rows(path: str | Path, filename: str = "", chem=None, *,
              table: str | None = None, sheet: str | None = None,
              limit: int = LIBRARY_MAX_RECORDS
              ) -> Iterator[dict]:
    """读取库文件 → 逐条产出原始行（流式，最多 limit 条）。

    达到 limit 立即停止（不再解析剩余内容），避免大文件/压缩炸弹先吃满内存。
    格式不支持、文件损坏、结构异常等都转成 ValueError（调用方转 400）。
    """
    path = Path(path)
    ext = Path(filename or path.name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            "不支持的格式：" + (ext or "(无扩展名)") +
            "；支持 " + " ".join(SUPPORTED_EXTENSIONS))

    def _bounded(gen: Iterator[dict]) -> Iterator[dict]:
        for i, row in enumerate(gen):
            if i >= limit:
                return
            yield row

    if ext in (".sdf", ".sd", ".mol"):
        if chem is None:
            raise ValueError("缺少 RDKit 结构模块，无法解析 SDF/MOL")
        rows = chem.read_sdf(str(path))
        yield from _bounded(iter(rows))
        return

    if ext in (".smi", ".smiles", ".txt"):
        text = _decode_text(path.read_bytes())
        yield from _bounded(iter(_parse_smiles_text(text)))
        return

    if ext in (".csv", ".tsv"):
        text = _decode_text(path.read_bytes())
        yield from _bounded(iter(_parse_csv(text, ext)))
        return

    if ext in (".xlsx", ".xlsm"):
        yield from _bounded(_parse_xlsx(path, sheet))
        return

    if ext == ".json":
        text = _decode_text(path.read_bytes())
        try:
            data = json.loads(text)
        except Exception as exc:                      # noqa: BLE001
            raise ValueError("JSON 解析失败：" + str(exc)) from exc
        if isinstance(data, dict):
            for k in ("items", "data", "samples", "records", "rows", "library", "list"):
                if isinstance(data.get(k), list):
                    data = data[k]
                    break
            else:
                data = [data]
        if not isinstance(data, list):
            raise ValueError("JSON 需要是对象数组")
        rows = (item if isinstance(item, dict)
                else ({"smiles": item.strip()} if isinstance(item, str) and item.strip()
                      else {}) for item in data)
        yield from _bounded(rows)
        return

    if ext in (".db", ".sqlite", ".sqlite3"):
        yield from _bounded(_parse_sqlite(path, table))
        return

    raise ValueError("不支持的格式：" + ext)
