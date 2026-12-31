# -*- coding: utf-8 -*-
"""Store 的域Mixin：由 store.py 按职责拆分，方法体保持一致。"""
from __future__ import annotations

from store_schema import SCHEMA, now
import json
import os
import re
import sqlite3


class StoreMigrationsMixin:
    def _migrate(self):
        """老库补新列（SQLite 没有 ADD COLUMN IF NOT EXISTS）。"""
        for table in ("samples", "reactions"):
            cols = {r["name"] for r in self.q(f"PRAGMA table_info({table})")}
            for col, ddl in (("locked", "INTEGER DEFAULT 0"),
                             ("locked_at", "TEXT")):
                if col not in cols:
                    self.conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        comp_cols = {r["name"] for r in self.q(
            "PRAGMA table_info(reaction_components)")}
        if "actual" not in comp_cols:
            self.conn.execute(
                "ALTER TABLE reaction_components ADD COLUMN actual REAL")
        if "mw" not in comp_cols:
            self.conn.execute(
                "ALTER TABLE reaction_components ADD COLUMN mw REAL")
        if "source" not in comp_cols:
            self.conn.execute(
                "ALTER TABLE reaction_components ADD COLUMN source TEXT")
        if "functions" not in comp_cols:
            self.conn.execute(
                "ALTER TABLE reaction_components ADD COLUMN functions TEXT")
        # 2026-12-29 第二批：ORD is_desired_product + ICH 杂质分类
        for col, ddl in (("is_desired_product", "INTEGER DEFAULT 0"),
                         ("impurity_class", "TEXT")):
            if col not in comp_cols:
                self.conn.execute(
                    f"ALTER TABLE reaction_components ADD COLUMN {col} {ddl}")
                if col == "is_desired_product":
                    # 旧库已有「产物」行默认视为目标产物
                    self.conn.execute(
                        "UPDATE reaction_components SET is_desired_product=1 WHERE role='产物'")
        # 2026-12-29 第二批：ORD setup/workups/outcomes + RXNO 反应类型
        rxn_cols = {r["name"] for r in self.q("PRAGMA table_info(reactions)")}
        for col in ("setup", "workups", "outcomes",
                    "reaction_type_class", "reaction_type"):
            if col not in rxn_cols:
                self.conn.execute(f"ALTER TABLE reactions ADD COLUMN {col} TEXT")
        # 绘制：Ketcher 文字标注只有 KET 能保留，molfile/rxn 都会丢；
        # 老库补列后仍可用 data/smiles 正常编辑，保存新绘制时写入 ket/svg。
        draw_cols = {r["name"] for r in self.q("PRAGMA table_info(drawings)")}
        for col in ("ket", "svg", "png"):
            if col not in draw_cols:
                self.conn.execute(f"ALTER TABLE drawings ADD COLUMN {col} TEXT")
        # 药剂自身可带多个角色（建库时就定好，组成本时自动带出）
        samp_cols = {r["name"] for r in self.q("PRAGMA table_info(samples)")}
        if "roles" not in samp_cols:
            self.conn.execute("ALTER TABLE samples ADD COLUMN roles TEXT")
            # 回填：老库里角色只存在反应组成上，按药剂归纳一遍，别让新列全空
            acc: dict = {}
            for r in self.q("SELECT sample_id, role, COUNT(*) AS n FROM reaction_components"
                            " WHERE sample_id IS NOT NULL AND role IS NOT NULL AND role<>''"
                            " GROUP BY sample_id, role ORDER BY n DESC"):
                lst = acc.setdefault(r["sample_id"], [])
                if r["role"] not in lst:
                    lst.append(r["role"])
            for sid, roles in acc.items():
                self.conn.execute("UPDATE samples SET roles=? WHERE id=?",
                                  (",".join(roles), sid))
        # 库存与安全 / 法规合规字段：新库由 SCHEMA 建好，老库自动补列
        for col, ddl in (
            ("supplier", "TEXT"), ("batch", "TEXT"), ("expiry_date", "TEXT"),
            ("storage_cond", "TEXT"), ("opened_date", "TEXT"), ("stock_min", "TEXT"),
            ("hazard", "TEXT"), ("sds_url", "TEXT"), ("hazard_class", "TEXT"),
            ("control_type", "TEXT"), ("filing_no", "TEXT"), ("dual_lock", "INTEGER"),
        ):
            if col not in samp_cols:
                self.conn.execute(f"ALTER TABLE samples ADD COLUMN {col} {ddl}")
        # 端基构型：手动标注 α/β（空=未填，导出时可按结构推定）
        if "anomer" not in samp_cols:
            self.conn.execute("ALTER TABLE samples ADD COLUMN anomer TEXT")
        # 2026-12-29：GB 30000 GHS 结构化、危化品目录序号、GB/T 37885 五位编码、InChIKey
        for col in ("ghs_signal", "ghs_codes", "hazard_list_no",
                    "category_code", "inchikey", "location_path"):
            if col not in samp_cols:
                self.conn.execute(f"ALTER TABLE samples ADD COLUMN {col} TEXT")
        # ICH Q3C 残留溶剂分级、ICH Q7/Q11 GMP 起点标识
        for col, ddl in (("ich_solvent_class", "TEXT"),
                         ("gmp_starting_material", "INTEGER DEFAULT 0")):
            if col not in samp_cols:
                self.conn.execute(f"ALTER TABLE samples ADD COLUMN {col} {ddl}")
        # 幂等回填 InChIKey（已有结构的旧药剂）
        try:
            from rdkit import Chem
            blanks = self.q("SELECT id, smiles, molfile FROM samples "
                            "WHERE inchikey IS NULL OR inchikey=''")
            for r in blanks:
                mol = None
                if r["smiles"]:
                    mol = Chem.MolFromSmiles(r["smiles"])
                if mol is None and r["molfile"]:
                    mol = Chem.MolFromMolBlock(r["molfile"], removeHs=False)
                if mol is not None:
                    key = Chem.MolToInchiKey(mol)
                    if key:
                        self.conn.execute("UPDATE samples SET inchikey=? WHERE id=?",
                                          (key, r["id"]))
        except Exception:                           # noqa: BLE001 —— 环境无 RDKit 不阻塞启动
            pass
        # 标签：JSON 数组 [{"name":..., "color":"#rrggbb"}, ...]，两表都补列
        for table in ("samples", "reactions"):
            cols = {r["name"] for r in self.q(f"PRAGMA table_info({table})")}
            if "tags" not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN tags TEXT")
        self._migrate_fts()
        self._migrate_templates()
        self._migrate_rev()
        self._migrate_global_samples()
        self._migrate_attachment_paths()
        self.conn.commit()

    def _migrate_global_samples(self):
        """【2026-12-30 废弃】旧版「药剂全局库」每次打开都清空 collection_id。

        现已改为药剂库与反应库同级、药剂可归属药剂库，继续无条件清空会每次
        打开数据库都把药剂库归属抹掉；旧库归属归一改由 _migrate_dual_libraries 完成。
        """
        return
        try:
            cols = {r["name"] for r in self.q("PRAGMA table_info(samples)")}
            if "collection_id" in cols:
                self.conn.execute(
                    "UPDATE samples SET collection_id=NULL WHERE collection_id IS NOT NULL")
        except sqlite3.Error:
            pass

    def _migrate_attachment_paths(self):
        """把旧库中 attachments.path 的绝对路径归一为相对 attach_dir 的路径。

        支持 ``D:\\...\\attachments\\<尾段>``（旧版 22_ELN、旧备份）映射到
        当前数据目录；幂等，每次 Store 打开都安全执行。
        """
        try:
            rows = self.q("SELECT id, path FROM attachments "
                          "WHERE path IS NOT NULL AND path<>''")
        except sqlite3.Error:
            return
        attach = os.path.abspath(self.attach_dir)
        for r in rows:
            raw = str(r["path"] or "").strip()
            if not raw:
                continue
            rel = raw
            if os.path.isabs(raw):
                try:
                    rp = os.path.relpath(os.path.abspath(raw), attach)
                except ValueError:
                    rp = ".."
                if rp and not rp.startswith(".."):
                    rel = rp
                else:
                    parts = raw.replace("\\", "/").split("/")
                    low = [p.lower() for p in parts]
                    idxs = [i for i, p in enumerate(low) if p == "attachments"]
                    if idxs and idxs[-1] + 1 < len(parts):
                        tail = [p for p in parts[idxs[-1] + 1:] if p]
                        if tail:
                            rel = "/".join(tail)
                    elif os.path.isfile(os.path.join(attach, os.path.basename(raw))):
                        rel = os.path.basename(raw)
            rel = os.path.normpath(rel).replace("\\", "/")
            if rel != raw:
                self.conn.execute("UPDATE attachments SET path=? WHERE id=?",
                                  (rel, r["id"]))

    def _migrate_rev(self):
        """库内单调修订号：任何反应/绘图的增删改都会原子递增 meta.data_rev。

        缓存键使用它代替分钟精度的 updated/行数，避免同一分钟内修改记录后
        仍命中旧缓存。触发器放在数据库侧，无论从哪个连接/线程写入都会生效。
        """
        self.conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES ('data_rev', '0')")
        for table in ("reactions", "drawings"):
            for tag in ("ai", "au", "ad"):
                self.conn.execute(f"DROP TRIGGER IF EXISTS trg_rev_{table}_{tag}")
            for tag, event in (("ai", "INSERT"), ("au", "UPDATE"), ("ad", "DELETE")):
                self.conn.execute(f"""
                    CREATE TRIGGER trg_rev_{table}_{tag}
                    AFTER {event} ON {table}
                    BEGIN
                        INSERT OR IGNORE INTO meta(key, value) VALUES ('data_rev', '0');
                        UPDATE meta SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT)
                            WHERE key = 'data_rev';
                    END
                """)

    # ------------------------------------------------------------ FTS5 全文索引
    def _migrate_fts(self):
        """建 FTS5 全文索引（外部内容表 + 触发器），旧库自动回填。

        SQLite 没编 FTS5 时静默跳过，搜索退回原来的 LIKE。
        """
        try:
            self.q("CREATE VIRTUAL TABLE IF NOT EXISTS fts_probe USING fts5(x)")
            self.q("DROP TABLE IF EXISTS fts_probe")
        except sqlite3.OperationalError:
            self.fts = False
            return
        self.fts = True
        # 触发器每次重建（开发期语义可能变过，IF NOT EXISTS 会留旧版）
        for t in ("trg_samples_ai", "trg_samples_au", "trg_samples_ad",
                  "trg_reactions_ai", "trg_reactions_au", "trg_reactions_ad",
                  "trg_blocks_ai", "trg_blocks_au", "trg_blocks_ad"):
            self.conn.execute(f"DROP TRIGGER IF EXISTS {t}")
        self.conn.executescript("""
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_samples USING fts5(
                name, code, cas, formula, note, smiles,
                content='samples', content_rowid='id');
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_reactions USING fts5(
                title, code, conditions, procedure, note,
                content='reactions', content_rowid='id');
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_blocks USING fts5(
                text, owner_type UNINDEXED, owner_id UNINDEXED);
            CREATE TRIGGER trg_samples_ai AFTER INSERT ON samples BEGIN
                INSERT INTO fts_samples(rowid, name, code, cas, formula, note, smiles)
                VALUES (new.id, new.name, new.code, new.cas, new.formula,
                        new.note, new.smiles); END;
            CREATE TRIGGER trg_samples_au AFTER UPDATE ON samples BEGIN
                INSERT INTO fts_samples(fts_samples, rowid, name, code, cas, formula, note, smiles)
                VALUES ('delete', old.id, old.name, old.code, old.cas, old.formula,
                        old.note, old.smiles);
                INSERT INTO fts_samples(rowid, name, code, cas, formula, note, smiles)
                VALUES (new.id, new.name, new.code, new.cas, new.formula,
                        new.note, new.smiles); END;
            CREATE TRIGGER trg_samples_ad AFTER DELETE ON samples BEGIN
                INSERT INTO fts_samples(fts_samples, rowid, name, code, cas, formula, note, smiles)
                VALUES ('delete', old.id, old.name, old.code, old.cas, old.formula,
                        old.note, old.smiles); END;
            CREATE TRIGGER trg_reactions_ai AFTER INSERT ON reactions BEGIN
                INSERT INTO fts_reactions(rowid, title, code, conditions, procedure, note)
                VALUES (new.id, new.title, new.code, new.conditions,
                        new.procedure, new.note); END;
            CREATE TRIGGER trg_reactions_au AFTER UPDATE ON reactions BEGIN
                INSERT INTO fts_reactions(fts_reactions, rowid, title, code, conditions, procedure, note)
                VALUES ('delete', old.id, old.title, old.code, old.conditions,
                        old.procedure, old.note);
                INSERT INTO fts_reactions(rowid, title, code, conditions, procedure, note)
                VALUES (new.id, new.title, new.code, new.conditions,
                        new.procedure, new.note); END;
            CREATE TRIGGER trg_reactions_ad AFTER DELETE ON reactions BEGIN
                INSERT INTO fts_reactions(fts_reactions, rowid, title, code, conditions, procedure, note)
                VALUES ('delete', old.id, old.title, old.code, old.conditions,
                        old.procedure, old.note); END;
            CREATE TRIGGER trg_blocks_ai AFTER INSERT ON blocks BEGIN
                INSERT INTO fts_blocks(rowid, text, owner_type, owner_id)
                VALUES (new.rowid, new.content, new.owner_type, new.owner_id); END;
            CREATE TRIGGER trg_blocks_au AFTER UPDATE ON blocks BEGIN
                DELETE FROM fts_blocks WHERE rowid = old.rowid;
                INSERT INTO fts_blocks(rowid, text, owner_type, owner_id)
                VALUES (new.rowid, new.content, new.owner_type, new.owner_id); END;
            CREATE TRIGGER trg_blocks_ad AFTER DELETE ON blocks BEGIN
                DELETE FROM fts_blocks WHERE rowid = old.rowid;
            END;
        """)
        # 旧库回填：索引空了就灌一遍（fts_blocks 用 blocks.id 做 rowid 对齐）
        n_f = self.one("SELECT COUNT(*) AS n FROM fts_samples")["n"]
        n_d = self.one("SELECT COUNT(*) AS n FROM samples")["n"]
        if n_d and not n_f:
            self.conn.execute(
                "INSERT INTO fts_samples(rowid, name, code, cas, formula, note, smiles) "
                "SELECT id, name, code, cas, formula, note, smiles FROM samples")
            self.conn.execute(
                "INSERT INTO fts_reactions(rowid, title, code, conditions, procedure, note) "
                "SELECT id, title, code, conditions, procedure, note FROM reactions")
            self.conn.execute("DELETE FROM fts_blocks")
            self.conn.execute(
                "INSERT INTO fts_blocks(rowid, text, owner_type, owner_id) "
                "SELECT id, content, owner_type, owner_id FROM blocks")

    @staticmethod
    def _fts_query(keyword: str) -> str:
        """把用户输入转成 FTS5 前缀查询：'benz 苯' -> '"benz"* "苯"*'。"""
        toks = [t for t in re.split(r"\s+", keyword.strip()) if t]
        return " ".join(f'"{t.replace(chr(34), "")}"*' for t in toks)

    def _match_ids(self, table: str, keyword: str) -> list[int]:
        """FTS5 查一组 rowid；查询语法不合法就退回普通词。"""
        try:
            q = self._fts_query(keyword)
            rows = self.q(f"SELECT rowid FROM {table} WHERE {table} MATCH ?",
                          (q,))
            ids = [r["rowid"] for r in rows]
            if ids:
                return ids
            # 前缀没命中再试整词
            return [r["rowid"] for r in
                    self.q(f"SELECT rowid FROM {table} WHERE {table} MATCH ?",
                           (f'"{keyword}"',))]
        except sqlite3.OperationalError:
            return []

    def _match_blocks(self, owner_type: str, keyword: str) -> list[int]:
        """笔记内容命中的 owner_id 列表。"""
        try:
            q = self._fts_query(keyword)
            rows = self.q("SELECT owner_id FROM fts_blocks "
                          "WHERE fts_blocks MATCH ? AND owner_type=?",
                          (q, owner_type))
            ids = [r["owner_id"] for r in rows]
            if ids:
                return ids
            rows = self.q("SELECT owner_id FROM fts_blocks "
                          "WHERE fts_blocks MATCH ? AND owner_type=?",
                          (f'"{keyword}"', owner_type))
            return [r["owner_id"] for r in rows]
        except sqlite3.OperationalError:
            return []

    # ------------------------------------------------------------ 反应模板
    def _migrate_templates(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS templates (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                name    TEXT NOT NULL,
                kind    TEXT DEFAULT 'reaction',
                content TEXT,
                created TEXT
            )""")

    def templates(self, kind="reaction"):
        return self.q("SELECT * FROM templates WHERE kind=? ORDER BY id DESC",
                      (kind,))

    def add_template(self, name: str, content: str, kind="reaction") -> int:
        return self.run("INSERT INTO templates(name, kind, content, created) "
                        "VALUES (?,?,?,?)", (name, kind, content, now()))

    def update_template(self, tid: int, **kw):
        if not kw:
            return
        sets = ", ".join(f"{k}=?" for k in kw)
        self.run(f"UPDATE templates SET {sets} WHERE id=?",
                 tuple(kw.values()) + (tid,))

    def delete_template(self, tid: int):
        self.run("DELETE FROM templates WHERE id=?", (tid,))

    # ------------------------------------------------------------ 基础
    def _seed(self):
        # 默认库全部交给 _migrate_dual_libraries：新库直接建「药剂默认库 +
        # 反应默认库」两个，不再先塞一个既非数据也非默认的「我的实验」。
        self._migrate_dual_libraries()
        self._migrate_component_ref_code()
        self._migrate_collection_lock()
        self._seed_notebook()

    def _migrate_collection_lock(self):
        """2026-12-30：库级锁定标记（幂等，旧库直接补列）。

        旧版 7be656c 曾允许锁定/归档默认库；现在默认库禁止锁定且没有行操作，
        升级时把这类遗留状态恢复为未锁（已正式签名的记录保留签名只读）。
        """
        cols = {r["name"] for r in self.q("PRAGMA table_info(collections)")}
        if "locked" not in cols:
            self.conn.execute("ALTER TABLE collections ADD COLUMN locked INTEGER DEFAULT 0")
            self.conn.commit()
        bad_defaults = self.q(
            "SELECT id FROM collections WHERE is_default=1 AND COALESCE(locked,0)<>0")
        if bad_defaults:
            has_sig = self.one(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='record_signatures'")
            for kind, table in (("sample", "samples"), ("reaction", "reactions")):
                if has_sig:
                    self.conn.execute(
                        f"UPDATE {table} SET locked=0, locked_at=NULL "
                        f"WHERE locked=1 AND collection_id IN "
                        f"(SELECT id FROM collections WHERE is_default=1) "
                        f"AND NOT EXISTS (SELECT 1 FROM record_signatures sg "
                        f"WHERE sg.owner_type=? AND sg.owner_id={table}.id "
                        f"AND sg.status='signed')", (kind,))
                else:
                    self.conn.execute(
                        f"UPDATE {table} SET locked=0, locked_at=NULL "
                        f"WHERE locked=1 AND collection_id IN "
                        f"(SELECT id FROM collections WHERE is_default=1)")
            self.conn.execute("UPDATE collections SET locked=0 WHERE is_default=1")
            self.conn.commit()

    def _migrate_component_ref_code(self):
        """2026-12-30：反应组分的原始手填编号列（幂等，旧库直接补列）。"""
        cols = {r["name"] for r in self.q("PRAGMA table_info(reaction_components)")}
        if "ref_code" not in cols:
            self.conn.execute("ALTER TABLE reaction_components ADD COLUMN ref_code TEXT")
            self.conn.commit()

    def _migrate_dual_libraries(self):
        """2026-12-30：药剂库与反应库拆成同级两套独立库。

        * collections.kind ∈ {'reaction','sample'}，is_default=1 为各类默认库（禁删整库）
        * 旧集合归 reaction；补建反应默认库与药剂默认库
        * 旧「药剂全局库」里的药剂归入一个药剂库（旧库沿用「尿嘧啶核苷库」名）
        * samples 新增 name_en（英文名），幂等

        迁移只做一次（meta.dual_libraries_migrated）：用户之后重命名/删除
        尿嘧啶核苷库时，重启不会再凭空建回来。
        """
        c_cols = {r["name"] for r in self.q("PRAGMA table_info(collections)")}
        had_kind = "kind" in c_cols
        if not had_kind:
            self.conn.execute("ALTER TABLE collections ADD COLUMN kind TEXT NOT NULL DEFAULT 'reaction'")
        if "is_default" not in c_cols:
            self.conn.execute("ALTER TABLE collections ADD COLUMN is_default INTEGER DEFAULT 0")
        s_cols = {r["name"] for r in self.q("PRAGMA table_info(samples)")}
        if "name_en" not in s_cols:
            self.conn.execute("ALTER TABLE samples ADD COLUMN name_en TEXT")
        # 每类各保证唯一一个默认库（多余标记归零，避免删库搬迁目标漂移）
        for kind in ("reaction", "sample"):
            rows = self.q("SELECT id FROM collections WHERE kind=? AND is_default=1 ORDER BY id",
                          (kind,))
            for extra in rows[1:]:
                self.conn.execute("UPDATE collections SET is_default=0 WHERE id=?", (extra["id"],))
            if not rows:
                self.conn.execute(
                    "INSERT INTO collections(name, parent_id, kind, is_default) VALUES (?,NULL,?,1)",
                    ("默认库", kind))
        # 一次性归一：旧版可能把药剂留在 NULL 或反应集合下（旧库/旧备份/半升级库）。
        # 不能按库名判断是否「已经迁移过」，否则用户改名/删库后会再次触发。
        if not self.get_meta("dual_libraries_migrated"):
            bad = self.q(
                "SELECT s.id FROM samples s LEFT JOIN collections c ON c.id=s.collection_id "
                "WHERE c.id IS NULL OR c.kind<>'sample'")
            if bad:
                existing = self.one(
                    "SELECT id FROM collections WHERE kind='sample' AND name='尿嘧啶核苷库' "
                    "ORDER BY id LIMIT 1")
                if existing is not None:
                    target_id = existing["id"]
                elif not had_kind:
                    # 从旧「药剂全局库」首次升级：沿用旧数据对应的库名，方便用户识别。
                    target_id = self.conn.execute(
                        "INSERT INTO collections(name, parent_id, kind, is_default) "
                        "VALUES ('尿嘧啶核苷库',NULL,'sample',0)").lastrowid
                else:
                    # 已经是双库结构、只是残留了坏归属：归到药剂默认库。
                    target_id = self.default_collection_id("sample")
                self.conn.execute(
                    "UPDATE samples SET collection_id=? "
                    "WHERE collection_id IS NULL OR collection_id NOT IN "
                    "(SELECT id FROM collections WHERE kind='sample')",
                    (target_id,))
            self.set_meta("dual_libraries_migrated", "1")
        self.conn.commit()

    def _seed_notebook(self):
        """演示库灌一份示例笔记，只灌一次。

        用 meta 打标记而不是「blocks 为空就灌」——否则用户把笔记删干净，
        下次启动又会被塞回来。
        """
        if self.get_meta("notebook_seeded"):
            return
        row = self.one("SELECT id FROM reactions ORDER BY id LIMIT 1")
        if row is None:
            return
        rid = row["id"]
        demo = [
            ("text", {"md": "## 目标\n把苯甲醛氧化成苯甲酸，验证 Pinnick 条件放大到 5 g 还稳不稳。\n\n"
                             "**注意**：NaClO₂ 要分批加，内温压在 25 ℃ 以下，否则容易放出 ClO₂。"}),
            ("step", {"title": "配亚氯酸钠溶液", "time": "10 min",
                      "body": "NaClO₂（1.2 eq）溶于 20 mL 水，冰浴预冷备用。",
                      "done": True}),
            ("step", {"title": "滴加氧化剂", "time": "30 min",
                      "body": "0–5 ℃ 下 30 min 内滴完，TLC 跟踪（EA:PE = 1:2）。",
                      "done": False}),
            ("chem", {"smiles": "O=C(O)c1ccccc1", "caption": "产物：苯甲酸"}),
            ("table", {"cols": ["时间点", "内温 / ℃", "转化率 / %"],
                       "rows": [["0 min", "3", "0"],
                                ["30 min", "7", "62"],
                                ["90 min", "22", "100"]]}),
            ("calc", {"expr": 'n = 5.0 / mw("O=Cc1ccccc1")', "note": "底物摩尔数"}),
            ("calc", {"expr": 'yld(4.6, 0.85 * n * mw("O=C(O)c1ccccc1"))',
                      "note": "按 85% 理论量算实测收率"}),
        ]
        for i, (kind, content) in enumerate(demo):
            self.add_block("reaction", rid, kind, json.dumps(content, ensure_ascii=False), i)
        self.set_meta("notebook_seeded", "1")
