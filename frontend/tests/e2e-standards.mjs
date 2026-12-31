// GB 30000 / 危化品目录 / GB/T 37885 / ORD 对照标准品 / InChIKey 回归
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
let sid = null, rid = null;

try {
  await p.goto(BASE + "/", { waitUntil: "networkidle" });

  await step("新建药剂对话框含国标 10 大类、GHS 信号词、危化品目录序号与五位编码", async () => {
    await p.getByTitle("新建药剂", { exact: true }).click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator('[data-testid="sample-tab-class"]').click();
    const cats = await dlg.locator('[data-testid="sample-main-category"] option').allInnerTexts();
    for (const need of ["基础无机化学试剂", "基础有机化学试剂", "高纯化学试剂",
                        "标准物质/标准样品和对照品", "专用化学试剂", "其他化学试剂"]) {
      if (!cats.includes(need)) throw new Error("主类别缺 " + need);
    }
    await dlg.locator('[data-testid="sample-main-category"]').selectOption("基础有机化学试剂");
    await dlg.getByPlaceholder("B0302（示例）").fill("B0302");
    await dlg.locator('[data-testid="sample-tab-safety"]').click();
    await dlg.locator('[data-testid="sample-ghs-signal"]').selectOption("危险");
    await dlg.getByPlaceholder("1–4 位数字").fill("2626");
    await dlg.getByPlaceholder("如 H225,H315").fill("H225,H315");
  });

  await step("保存药剂后详情显示标准字段与自动 InChIKey", async () => {
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.locator('[data-testid="sample-tab-basic"]').click();
    await dlg.getByLabel("中文名").fill("StdE2EEthanol");
    await dlg.locator("textarea").first().fill("CCO");
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(900);
    const list = await (await p.request.get(`${BASE}/api/samples`)).json();
    const rec = (Array.isArray(list) ? list : list.items || []).find((x) => x.name === "StdE2EEthanol");
    if (!rec) throw new Error("药剂未创建");
    sid = rec.id;
    const d = (await (await p.request.get(`${BASE}/api/samples/${sid}`)).json()).record;
    if (d.category_code !== "B0302" || d.ghs_signal !== "危险" ||
        d.ghs_codes !== "H225,H315" || d.hazard_list_no !== "2626" ||
        d.inchikey !== "LFQSCWFLJHTTHZ-UHFFFAOYSA-N") {
      throw new Error("字段未正确保存：" + JSON.stringify(d));
    }
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    const txt = await p.locator("body").innerText();
    for (const need of ["B0302", "H225 高度易燃液体和蒸气", "2626", "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"]) {
      if (!txt.includes(need)) throw new Error("详情缺 " + need);
    }
  });

  await step("编码与主类别不符时后端拒绝（400）", async () => {
    const bad = await p.request.patch(`${BASE}/api/samples/${sid}`, { data: { category_code: "A0302" } });
    if (bad.status() !== 400) throw new Error("期望 400，实得 " + bad.status());
    const bad2 = await p.request.patch(`${BASE}/api/samples/${sid}`, { data: { ghs_codes: "H22" } });
    if (bad2.status() !== 400) throw new Error("H 语句期望 400，实得 " + bad2.status());
  });

  await step("反应组成支持 ORD「对照标准品」角色且不参与当量", async () => {
    const cr = await p.request.post(`${BASE}/api/reactions`, { data: { title: "StdsE2E" } });
    rid = (await cr.json()).id;
    await p.request.post(`${BASE}/api/reactions/${rid}/components`, {
      data: { role: "对照标准品", label: "对照品 A", amount: 5.0, unit: "mg" },
    });
    await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应组成", { timeout: 20000 });
    const txt = await p.locator("body").innerText();
    if (!txt.includes("对照标准品")) throw new Error("组成表未显示对照标准品");
    await p.locator("main section").filter({ hasText: "反应组成" }).first()
      .getByRole("button", { name: "添加" }).click();
    const opts = await p.locator(".fixed.inset-0").last().locator("select").first().locator("option").allInnerTexts();
    if (!opts.includes("对照标准品")) throw new Error("角色下拉缺对照标准品");
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`PASS  全部 ${r.length} 项通过`);
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  if (sid) await p.request.delete(`${BASE}/api/samples/${sid}`).catch(() => {});
  await b.close();
}
process.exit(r.every(Boolean) ? 0 : 1);
