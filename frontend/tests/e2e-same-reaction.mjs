// 相同反应实验按产率排序 + 反应级子结构搜索（Phoenix 借鉴 2）
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();

try {
  await step("相同反应 API 按产率降序（含造的测试数据）", async () => {
    const d = await (await p.request.get(`${BASE}/api/routes/same-reaction/5`)).json();
    if (!d.ok) throw new Error("API 不 ok");
    const ys = d.experiments.map((e) => e.yield_pct).filter((x) => x != null);
    for (let i = 1; i < ys.length; i++) {
      if (ys[i] > ys[i - 1]) throw new Error(`产率未降序: ${ys}`);
    }
    if (ys.length < 2) throw new Error("测试数据不足，无法验证排序");
  });

  await step("子结构搜索 API 命中 7-49 的反应物", async () => {
    const d = await (await p.request.get(
      `${BASE}/api/routes/search?smarts=${encodeURIComponent("[nH]c(=O)[nH]c(=O)")}`)).json();
    const hit = d.hits.find((h) => h.code === "7-49");
    if (!hit) throw new Error("没命中 7-49：" + JSON.stringify(d.hits));
    if (!hit.where.includes("reactant")) throw new Error("没标出反应物位置");
  });

  await step("前端相同反应实验卡片显示并按产率排序", async () => {
    await p.goto(`${BASE}/#/reaction/5`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=相同反应实验", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "相同反应实验" }).first();
    await card.getByText("88.5 %").waitFor({ timeout: 5000 });
    const t = await card.innerText();
    if (t.indexOf("88.5") > t.indexOf("35.0")) throw new Error("界面顺序不对");
  });

  await step("前端子结构搜索可用", async () => {
    const card = p.locator("section").filter({ hasText: "相同反应实验" }).first();
    await card.locator("input").fill("[nH]c(=O)[nH]c(=O)");
    await card.getByRole("button", { name: "搜索", exact: true }).click();
    await card.getByText("7-49").waitFor({ timeout: 10000 });
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
