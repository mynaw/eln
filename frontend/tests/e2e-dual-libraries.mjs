// 双库（药剂库/反应库同级互不隶属）、中英文名称、发送到库、药剂详情隐藏历史签名定稿
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let srcLib = null, dstLib = null, sid = null;

try {
  await p.goto(BASE + "/", { waitUntil: "networkidle" });
  await p.waitForSelector('[data-testid="sidebar-all-samples"]', { timeout: 15000 });

  await step("侧栏分药剂库与反应库两组，含两套默认库与尿嘧啶核苷库", async () => {
    const body = await p.locator("aside").innerText();
    for (const need of ["药剂库", "反应库", "默认库", "尿嘧啶核苷库", "全部药剂", "全部反应"]) {
      if (!body.includes(need)) throw new Error("侧栏缺少 " + need);
    }
    const cols = (await (await p.request.get(`${BASE}/api/collections`)).json()).items;
    if (!cols.some((c) => c.kind === "sample" && c.is_default)) throw new Error("缺药剂默认库");
    if (!cols.some((c) => c.kind === "reaction" && c.is_default)) throw new Error("缺反应默认库");
    const uracil = cols.find((c) => c.name === "尿嘧啶核苷库");
    if (!uracil || uracil.kind !== "sample") throw new Error("尿嘧啶核苷库类型不对");
    const defSample = cols.find((c) => c.kind === "sample" && c.is_default);
    const bad = await p.request.delete(`${BASE}/api/collections/${defSample.id}`);
    if (bad.status() !== 400) throw new Error("默认库未禁止删除");
  });

  await step("新建药剂库与反应库互不隶属，删库条目归默认库", async () => {
    const a = await p.request.post(`${BASE}/api/collections`, { data: { name: "E2E药剂库A", kind: "sample" } });
    const c = await p.request.post(`${BASE}/api/collections`, { data: { name: "E2E药剂库B", kind: "sample" } });
    const rx = await p.request.post(`${BASE}/api/collections`, { data: { name: "E2E反应库", kind: "reaction" } });
    srcLib = (await a.json()).id; dstLib = (await c.json()).id;
    const rxid = (await rx.json()).id;
    const cross = await p.request.patch(`${BASE}/api/collections/${srcLib}`, { data: { parent_id: rxid } });
    if (cross.status() !== 400) throw new Error("跨类父子未被拒绝");
    const created = await p.request.post(`${BASE}/api/samples`, {
      data: { name: "双库测试药剂", name_en: "DualLibSample", collection_id: srcLib },
    });
    sid = (await created.json()).id;
    const del = await p.request.delete(`${BASE}/api/collections/${srcLib}`);
    if (del.status() !== 200) throw new Error("删除普通药剂库失败");
    const d = await (await p.request.get(`${BASE}/api/samples/${sid}`)).json();
    const def = (await (await p.request.get(`${BASE}/api/collections?kind=sample`)).json())
      .items.find((x) => x.is_default);
    if (d.record.collection_id !== def.id) throw new Error("删库后药剂未归药剂默认库");
    srcLib = def.id;
    await p.request.delete(`${BASE}/api/collections/${rxid}`);
  });

  await step("中英文名称显示、药剂卡片发送到库复制", async () => {
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await p.reload({ waitUntil: "networkidle" });   // hash 导航不刷新文档，需重载拉取新库列表
    await p.waitForSelector("text=关键信息", { timeout: 15000 });
    const body = await p.locator("body").innerText();
    if (!body.includes("英文名") || !body.includes("DualLibSample")) throw new Error("详情未显示英文名");
    for (const t of ["历史", "签名", "定稿"]) {
      if (await p.getByRole("button", { name: t, exact: true }).count()) throw new Error("药剂详情仍有按钮 " + t);
    }
    await p.locator('div[role="button"]').filter({ hasText: "双库测试药剂" })
      .locator('[data-testid="sample-send"]').click();
    const dlg = p.locator("[data-eln-dialog]").last();
    await dlg.locator('[data-testid="send-target-lib"]').selectOption(String(dstLib));
    await dlg.getByRole("button", { name: "复制并发送" }).click();
    let copied = null;
    for (let i = 0; i < 25; i++) {
      const items = await (await p.request.get(`${BASE}/api/samples?collection=${dstLib}`)).json();
      copied = items.find((x) => x.name_en === "DualLibSample");
      if (copied) break;
      await new Promise((x) => setTimeout(x, 200));
    }
    if (!copied || copied.id === sid) throw new Error("目标库未出现复制副本");
    const orig = await (await p.request.get(`${BASE}/api/samples/${sid}`)).json();
    if (orig.record.collection_id !== srcLib) throw new Error("原库药剂被改动");
    await p.request.delete(`${BASE}/api/samples/${copied.id}`);
    await p.request.delete(`${BASE}/api/collections/${dstLib}`);
  });

  await step("反应详情仍保留历史/签名/定稿", async () => {
    // 真实库的业务库可能处于库级锁定，固定 id=1 会显示「解锁」而非「定稿」；
    // 在默认反应库临时建一条未锁定记录，保证断言与数据锁状态无关。
    const rr = await p.request.post(`${BASE}/api/reactions`,
      { data: { title: "E2E双库-反应详情按钮" } });
    if (rr.status() !== 200) throw new Error("创建临时反应失败：" + rr.status());
    const rid = (await rr.json()).id;
    try {
      await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
      await p.waitForSelector("text=关键信息", { timeout: 15000 });
      for (const t of ["历史", "签名", "定稿"]) {
        if (!(await p.getByRole("button", { name: t, exact: true }).count())) throw new Error("反应详情缺 " + t);
      }
    } finally {
      await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
    }
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`RESULT ${r.filter(Boolean).length}/${r.length} 通过`);
} finally {
  if (sid) await p.request.delete(`${BASE}/api/samples/${sid}`).catch(() => {});
  await b.close();
}
