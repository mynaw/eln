// 药剂全局库约定：编辑对话框无归属集合；搜索词不跨页签导致「反应丢失」
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });

try {
  const allReactions = await (await p.request.get(`${BASE}/api/reactions`)).json();
  const reactTotal = allReactions.length;

  await step("编辑药剂对话框没有「归属集合」字段", async () => {
    await p.goto(`${BASE}/#/sample/2`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=编辑", { timeout: 15000 }).catch(() => {});
    await p.getByRole("button", { name: "编辑", exact: true }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.waitFor({ timeout: 5000 });
    if (await dlg.locator("text=归属集合").count()) {
      throw new Error("编辑药剂对话框仍显示归属集合");
    }
    await dlg.getByRole("button", { name: "取消" }).click();
  });

  await step("新建药剂不绑定集合归属", async () => {
    const before = (await (await p.request.get(`${BASE}/api/samples`)).json()).length;
    const res = await p.request.post(`${BASE}/api/samples`, {
      data: { name: "E2E全局药剂", collection_id: 1 },
    });
    if (res.status() !== 200) throw new Error("创建失败 " + res.status());
    const id = (await res.json()).id;
    const one = await (await p.request.get(`${BASE}/api/samples/${id}`)).json();
    if (one.collection_id) throw new Error("药剂仍带 collection_id=" + one.collection_id);
    const after = (await (await p.request.get(`${BASE}/api/samples`)).json()).length;
    if (after !== before + 1) throw new Error("全库药剂计数未增加");
  });

  await step("集合计数/检索/SDF导出均视药剂为全局库", async () => {
    const colls = await (await p.request.get(`${BASE}/api/collections`)).json();
    if (colls.items.some((c) => c.samples !== 0) || colls.orphan.samples !== 0) {
      throw new Error("集合仍统计药剂归属：" + JSON.stringify(colls));
    }
    const search = await (await p.request.get(
      `${BASE}/api/search?q=${encodeURIComponent("E2E全局药剂")}&collection=1`)).json();
    if (!search.items.some((x) => x.kind === "sample" && x.title === "E2E全局药剂")) {
      throw new Error("集合视图下检索不到全局药剂");
    }
    const sdfAll = await p.request.get(`${BASE}/api/export/sdf`);
    const sdfColl = await p.request.get(`${BASE}/api/export/sdf?collection=1`);
    if (sdfAll.status() !== 200 || sdfColl.status() !== 200 ||
        (await sdfAll.text()) !== (await sdfColl.text())) {
      throw new Error("SDF 导出仍受集合筛选影响");
    }
  });

  await step("药剂搜索词不残留到反应列表（不误以为反应丢失）", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    const box = p.getByPlaceholder("搜索名称 / 编号 / CAS");
    await box.fill("E2E全局药剂");
    await p.waitForTimeout(500);
    await p.getByRole("button", { name: /^反应/ }).first().click();
    await p.waitForTimeout(700);
    if (await box.inputValue() !== "") throw new Error("切到反应页签后搜索词未清空");
    const tab = await p.locator("button", { hasText: "反应" }).first().innerText();
    const n = Number(tab.match(/(\d+)/)?.[1] ?? 0);
    if (n !== reactTotal) throw new Error(`反应数 ${n} != 全库 ${reactTotal}`);
  });

  await step("搜索无匹配时提示「没有匹配的记录」并可一键清除", async () => {
    const box = p.getByPlaceholder("搜索名称 / 编号 / CAS");
    await box.fill("绝对不存在的搜索词XYZ");
    await p.waitForTimeout(600);
    await p.getByText("没有匹配的记录").waitFor({ timeout: 5000 });
    await p.getByRole("button", { name: "清除筛选" }).click();
    await p.waitForTimeout(600);
    const tab = await p.locator("button", { hasText: "反应" }).first().innerText();
    const n = Number(tab.match(/(\d+)/)?.[1] ?? 0);
    if (n !== reactTotal) throw new Error("清除筛选后反应数未恢复：" + n);
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
console.log("console_errors:", errors.length ? errors : 0);
process.exitCode = r.every(Boolean) && errors.length === 0 ? 0 : 1;
