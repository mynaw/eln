// 三段反应式 SMILES（A>*>B）：详情显示反应式、自动组分跳过 * 占位、SMILES 组分画结构不显示原文
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};

const RXN = "CCOC(=O)c1ccccc1>*>NC(=O)c1ccccc1";
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 960 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let rid = null;

try {
  const resp = await p.request.post(`${BASE}/api/reactions`, {
    data: { title: "Scheme3partE2E" },
  });
  rid = (await resp.json()).id;
  await p.request.post(`${BASE}/api/drawings`, {
    data: { owner_type: "reaction", owner_id: rid, kind: "scheme", title: "反应式",
            smiles: RXN, data: RXN },
  });
  const sync = await p.request.post(`${BASE}/api/reactions/${rid}/components/from-scheme`, {
    data: { smiles: RXN },
  });
  if (!sync.ok()) throw new Error("from-scheme 失败 " + sync.status());

  const d = await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json();
  await step("三段反应式自动组分不含 * 占位", async () => {
    const roles = d.comps.map((c) => c.role);
    if (JSON.stringify(roles) !== JSON.stringify(["反应物", "产物"])) {
      throw new Error("组分角色不对：" + JSON.stringify(roles) + " / " +
        JSON.stringify(d.comps.map((c) => c.label)));
    }
    if (d.comps.some((c) => (c.label || "").trim() === "*")) throw new Error("仍有 * 组分");
  });

  await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=关键信息", { timeout: 20000 });
  await p.waitForTimeout(500);

  await step("反应式卡片显示反应式而非「待绘制」", async () => {
    const card = p.locator("main section").filter({ hasText: /^反应式/ }).first();
    const txt = await card.innerText();
    if (txt.includes("待绘制")) throw new Error("仍显示待绘制：" + txt.slice(0, 120));
    if (txt.includes("还没有结构或反应式")) throw new Error("仍显示没有结构或反应式");
    const imgs = await card.locator("img").count();
    if (imgs < 2) throw new Error("反应式左右结构图未显示，img=" + imgs);
  });

  await step("组成里 SMILES 组分画结构、不显示原始 SMILES 文本", async () => {
    const card = p.locator("main section").filter({ hasText: "反应组成" }).first();
    const imgs = await card.locator('[data-testid="component-smiles-structure"]').count();
    if (imgs !== 2) throw new Error("结构缩略图数量不对：" + imgs);
    const txt = await card.innerText();
    if (txt.includes("CCOC(=O)")) throw new Error("仍显示原始 SMILES 文本：" + txt.slice(0, 160));
    if (!txt.includes("来自反应式")) throw new Error("缺少「来自反应式」提示");
  });

  await step("手动改名组分后再次编辑保存反应式不重复生成组分", async () => {
    for (const [c, name] of [[d.comps[0], "7-62"], [d.comps[1], "7-63"]]) {
      const pr = await p.request.patch(`${BASE}/api/components/${c.id}`, { data: { label: name } });
      if (!pr.ok()) throw new Error("改名失败 " + pr.status());
    }
    const again = await p.request.post(`${BASE}/api/reactions/${rid}/components/from-scheme`, {
      data: { smiles: RXN },
    });
    if (!again.ok()) throw new Error("再次同步失败 " + again.status());
    const j = await again.json();
    if (j.added || j.removed) throw new Error("重复生成/删除了组分：" + JSON.stringify(j));
    const d2 = await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json();
    const labels = d2.comps.map((c) => c.label);
    if (JSON.stringify(labels) !== JSON.stringify(["7-62", "7-63"])) {
      throw new Error("组分数量或名称不对：" + JSON.stringify(labels));
    }
    await p.reload({ waitUntil: "networkidle" });
    await p.waitForSelector("text=7-62", { timeout: 10000 });
    const card = p.locator("main section").filter({ hasText: "反应组成" }).first();
    const rows = await card.locator("tbody tr").count();
    if (rows !== 2) throw new Error("界面组成行数不对：" + rows);
  });

  await step("手填编号未填摩尔质量时按序回填、不重复生成组分", async () => {
    const cr = await p.request.post(`${BASE}/api/reactions`, { data: { title: "E2E-无摩尔质量匹配" } });
    const tmpRid = (await cr.json()).id;
    try {
      for (const code of ["7-48", "7-49"]) {
        const ar = await p.request.post(`${BASE}/api/reactions/${tmpRid}/components`,
          { data: { role: "反应物", label: code } });
        if (!ar.ok()) throw new Error("手填组分失败 " + ar.status());
      }
      const sr = await p.request.post(`${BASE}/api/reactions/${tmpRid}/components/from-scheme`,
        { data: { smiles: "CCOC(=O)c1ccccc1.CCO>>NC(=O)c1ccccc1" } });
      const j = await sr.json();
      if (j.added !== 1 || j.removed !== 0 || (j.matched_by_order || []).length !== 2) {
        throw new Error("未按序回填或重复生成：" + JSON.stringify(j));
      }
      const dd = await (await p.request.get(`${BASE}/api/reactions/${tmpRid}`)).json();
      if (dd.comps.length !== 3) throw new Error("组分数不对：" + dd.comps.length);
      await p.goto(`${BASE}/#/reaction/${tmpRid}`, { waitUntil: "networkidle" });
      await p.waitForSelector("text=反应组成", { timeout: 10000 });
      const body = await p.locator("main section").filter({ hasText: "反应组成" }).first().innerText();
      if (!body.includes("7-48 · 来自反应式") || !body.includes("7-49 · 来自反应式")) {
        throw new Error("界面未保留原编号并标注来自反应式：" + body.slice(0, 300));
      }
    } finally {
      await p.request.delete(`${BASE}/api/reactions/${tmpRid}`).catch(() => {});
    }
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
