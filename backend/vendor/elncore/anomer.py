# -*- coding: utf-8 -*-
"""端基（α/β）构型判定与导出标签。

α/β 是糖/核苷的端基构型描述符（IUPAC 2-Carb-6），不是 CIP 的 R/S：
  * 端基碳（anomeric centre）= 环内同时连着环 O 与环外 O/N/S 的 C（醛糖型，带 1 个 H）
  * 参比原子 = 环 O 另一侧的环碳，且带一个 CH2–O/N/S… 环外基团（己吡喃糖 C5 / 戊呋喃糖 C4）
  * 端基取代基与参比基团在环同侧（cis）= β，异侧（trans）= α

判定只用拓扑手性（不依赖 2D 坐标/楔形键画法），也不依赖 D/L 系列——
映照（D↔L）时环上下同时翻转，cis/trans 关系不变，与 α/β 定义一致。

为避免误导，只对「干净」的常见糖环给结论；有任何不确定（多环、杂原子环、
端基连碳、无参比 CH2 基团、多端基中心等）一律返回空串，不猜。
"""
from __future__ import annotations

from rdkit import Chem

import chem

# 手性中心原子手性标签 → 方向符号（CCW=+1，CW=-1），与 RDKit 邻居顺序约定配套：
# 邻居基准顺序 = 显式邻居（按 bond 顺序）+ 隐式 H 放最后；与 CIP 校准一致（S=+1, R=-1）。
_CCW = Chem.ChiralType.CHI_TETRAHEDRAL_CCW
_CW = Chem.ChiralType.CHI_TETRAHEDRAL_CW

MANUAL_VALUES = ("α", "β")


def normalize_manual(value) -> str:
    """手动字段归一化：只认空 / α / β（兼容 alpha/beta 写法）；其余当未填写。"""
    s = str(value or "").strip().lower().rstrip("-")
    if s in ("α", "a", "alpha"):
        return "α"
    if s in ("β", "b", "beta"):
        return "β"
    return ""


def _perm_sign(seq: list[int]) -> int:
    inv = 0
    for i in range(len(seq)):
        for j in range(i + 1, len(seq)):
            if seq[i] > seq[j]:
                inv += 1
    return -1 if inv % 2 else 1


def _face_sign(atom, quartet: list[int]) -> int | None:
    """配体按 quartet 排列时的四面体取向符号（+1/-1）；缺手性标签返回 None。

    quartet 用原子索引，隐式 H 记 -1；必须正好覆盖该原子的全部配体。
    """
    base = [n.GetIdx() for n in atom.GetNeighbors()]
    if -1 in quartet and atom.GetTotalNumHs() == 1 and -1 not in base:
        base.append(-1)
    if len(base) != 4 or set(base) != set(quartet):
        return None
    perm = [base.index(x) for x in quartet]
    tag = atom.GetChiralTag()
    if tag == _CCW:
        ts = 1
    elif tag == _CW:
        ts = -1
    else:
        return None
    return ts * _perm_sign(perm)


def _ring_cycle(mol, ring: tuple[int, ...], o_idx: int) -> list[int] | None:
    """按环内单键走出以 o_idx 开头的环顺序（返回环上全部原子）。"""
    rset = set(ring)
    adj: dict[int, list[int]] = {i: [] for i in ring}
    n_bonds = 0
    for b in mol.GetBonds():
        a, c = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if a in rset and c in rset:
            adj[a].append(c)
            adj[c].append(a)
            n_bonds += 1
    if n_bonds != len(ring):
        return None
    o_nbrs = adj[o_idx]
    if len(o_nbrs) != 2:
        return None
    cyc = [o_idx, o_nbrs[0]]
    while len(cyc) < len(ring):
        nxt = [x for x in adj[cyc[-1]] if x != cyc[-2]]
        if len(nxt) != 1:
            return None
        cyc.append(nxt[0])
    return cyc if set(cyc) == rset else None


def _ring_labels(mol, ring: tuple[int, ...]) -> list[str]:
    """从一个 5/6 元环推断 α/β（可能是空列表/单个/多个）。"""
    rset = set(ring)
    symbols = [mol.GetAtomWithIdx(i).GetSymbol() for i in ring]
    # 正好 1 个环氧 + 其余全是碳；环内全是单键；环原子全 sp3
    if symbols.count("O") != 1 or symbols.count("C") != len(ring) - 1:
        return []
    if any(mol.GetAtomWithIdx(i).GetHybridization() != Chem.HybridizationType.SP3
           for i in ring):
        return []
    for b in mol.GetBonds():
        if b.GetBeginAtomIdx() in rset and b.GetEndAtomIdx() in rset:
            if b.GetBondType() != Chem.BondType.SINGLE:
                return []
    o_idx = ring[symbols.index("O")]
    cyc = _ring_cycle(mol, ring, o_idx)
    if cyc is None:
        return []

    out: list[str] = []
    # 环氧两侧的环碳：一个作端基碳，另一个作参比碳（两个方向都试）
    for c_idx, r_idx in ((cyc[1], cyc[-1]), (cyc[-1], cyc[1])):
        cycle = cyc if c_idx == cyc[1] else [cyc[0]] + list(reversed(cyc[1:]))
        c = mol.GetAtomWithIdx(c_idx)
        r = mol.GetAtomWithIdx(r_idx)
        if c.GetSymbol() != "C" or r.GetSymbol() != "C":
            continue
        # 端基碳：带 1 个 H + 1 个环外杂原子（O/N/S）；酮糖端基（无 H / 2 个环外碳）跳过
        if c.GetTotalNumHs() != 1:
            continue
        cn = [x.GetIdx() for x in c.GetNeighbors()]
        c_ring = [x for x in cn if x in rset]
        c_exo = [x for x in cn if x not in rset]
        if len(c_ring) != 2 or len(c_exo) != 1:
            continue
        # 端基连杂原子即可（O/N/S/卤素：糖苷、糖基卤苷、叠氮、硫苷都算）
        if mol.GetAtomWithIdx(c_exo[0]).GetAtomicNum() in (1, 6):
            continue
        # 参比碳：带 1 个 H + 1 个环外 CH2–X 基团（X 为 O/N/S/卤素；5'-脱氧等 CH3 跳过）
        if r.GetTotalNumHs() != 1:
            continue
        rn = [x.GetIdx() for x in r.GetNeighbors()]
        r_ring = [x for x in rn if x in rset]
        r_exo = [x for x in rn if x not in rset]
        if len(r_ring) != 2 or len(r_exo) != 1:
            continue
        g = mol.GetAtomWithIdx(r_exo[0])
        if g.GetSymbol() != "C" or g.GetTotalNumHs() != 2:
            continue
        g_others = [x.GetIdx() for x in g.GetNeighbors() if x.GetIdx() != r_idx]
        if len(g_others) != 1:
            continue
        x_atom = mol.GetAtomWithIdx(g_others[0])
        if x_atom.GetAtomicNum() <= 1 or x_atom.GetAtomicNum() == 6:
            continue

        # 环顺序统一：端基碳在 index 1、参比碳在末尾；
        # 各自取 [环上前一个, 环上后一个, 环外基团, H] 的四面体取向。
        # 同一环序下同号 = 两个环外基团在环同侧（cis）→ β；异号（trans）→ α。
        sc = _face_sign(c, [cycle[0], cycle[2], c_exo[0], -1])
        sr = _face_sign(r, [cycle[-2], cycle[0], r_exo[0], -1])
        if sc is None or sr is None:
            continue
        out.append("β" if sc == sr else "α")
    return out


def detect(mol) -> str:
    """从 RDKit Mol 判定端基构型：返回 'α' / 'β' / ''（不适用或不唯一）。"""
    if mol is None:
        return ""
    try:
        m = Chem.Mol(mol)
        try:
            m = Chem.RemoveHs(m)          # 显式 H 不是手性标签的 -1 占位，先去掉
        except Exception:                  # noqa: BLE001
            pass
        Chem.AssignStereochemistry(m, cleanIt=True, force=True)
    except Exception:                                  # noqa: BLE001
        return ""
    labels: list[str] = []
    for ring in m.GetRingInfo().AtomRings():
        if len(ring) in (5, 6):
            labels.extend(_ring_labels(m, ring))
    # 只在唯一确定时给结论：双糖/两个端基中心、或没有糖环 → 不猜
    if len(labels) == 1:
        return labels[0]
    return ""


def detect_record(record) -> str:
    """从数据库行（molfile 优先、退回 smiles）判定端基构型。"""
    if record is None:
        return ""
    try:
        keys = record.keys() if hasattr(record, "keys") else record
        if "molfile" in keys and record["molfile"]:
            # 统一走 chem.parse_molblock：兼容 Indigo V3000 头部并剔除立体集合伪标注
            mol = chem.parse_molblock(record["molfile"], sanitize=True, removeHs=False)
            if mol is not None:
                label = detect(mol)
                if label:
                    return label
        if "smiles" in keys and record["smiles"]:
            mol = Chem.MolFromSmiles(record["smiles"])
            if mol is not None:
                return detect(mol)
    except Exception:                                  # noqa: BLE001
        return ""
    return ""


def manual_value(record) -> str:
    """手动字段（samples.anomer）里填写的 α/β；未填/非法返回空串。"""
    if record is None:
        return ""
    try:
        keys = record.keys() if hasattr(record, "keys") else record
        if "anomer" not in keys:
            return ""
        return normalize_manual(record["anomer"])
    except Exception:                                  # noqa: BLE001
        return ""


def resolve(record) -> tuple[str, str]:
    """返回 (raw, display)。

    raw ∈ {'', 'α', 'β'}：有手动值用手动值，否则尝试结构推定；
    display 是给导出用的文本：手动值原样显示，自动推定标「（推定）」。
    """
    manual = manual_value(record)
    if manual:
        return manual, manual
    auto = detect_record(record)
    if auto:
        return auto, f"{auto}（推定）"
    return "", ""


def describe(record) -> str:
    """导出字段/结构图说明的显示文本（等同于 resolve 的 display）。"""
    return resolve(record)[1]
