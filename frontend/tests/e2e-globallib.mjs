// 药剂全局库：切换集合时药剂列表恒显示全部，反应按集合过滤
// 数量与集合动态取自 API，不硬编码旧种子库数字
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
p.on("dialog", (d) => d.accept());

// 数药剂 tab 标题上的条数
const sampleCount = async () => {
  const t = await p.locator("button", { hasText: "药剂" }).first().innerText();
  return Number(t.match(/(\d+)/)?.[1] ?? 0);
};
const reactionCount = async () => {
  const t = await p.locator("button", { hasText: "反应" }).first().innerText();
  return Number(t.match(/(\d+)/)?.[1] ?? 0);
};

try {
  const samples = await (await p.request.get(`${BASE}/api/samples`)).json();
  const colls = (await (await p.request.get(`${BASE}/api/collections`)).json()).items || [];
  const totalSamples = samples.length;
  const second = colls.length > 1 ? colls[1] : null;
  const keyword = samples.find((x) => /[\u4e00-\u9fa5]/.test(x.name || ""))?.name
    || samples[0]?.name || "";

  await step(`全部反应下药剂显示全库(${totalSamples})`, async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await p.waitForTimeout(500);
    const n = await sampleCount();
    if (n !== totalSamples) throw new Error(`期望 ${totalSamples} 条药剂，实际 ${n}`);
  });

  await step("药剂 tab 有全局库说明", async () => {
    const t = await p.locator("text=药剂为全局库").count();
    if (!t) throw new Error("没看到全局库说明");
  });

  await step(
    second
      ? `切到「${second.name}」药剂仍是全库(${totalSamples})，反应按集合过滤(${second.reactions})`
      : "当前仅一个集合，全部反应下药剂与反应计数与 API 一致",
    async () => {
      if (second) {
        await p.getByRole("button", { name: new RegExp(second.name) }).first().click();
        await p.waitForTimeout(700);
      }
      const sn = await sampleCount();
      if (sn !== totalSamples) throw new Error(`药剂应仍为 ${totalSamples}，实际 ${sn}`);
      await p.getByRole("button", { name: /^反应/ }).first().click();
      await p.waitForTimeout(400);
      const expected = second ? second.reactions : (await (await p.request.get(`${BASE}/api/reactions`)).json()).length;
      const rn = await reactionCount();
      if (rn !== expected) throw new Error(`反应应为 ${expected}，实际 ${rn}`);
    },
  );

  await step(`文本检索「${keyword}」仍能命中全局库药剂`, async () => {
    await p.getByRole("button", { name: /^药剂/ }).first().click();
    await p.waitForTimeout(300);
    const box = p.locator("input[placeholder]").first();
    await box.fill(keyword);
    await p.waitForTimeout(700);
    const hit = await p.getByText(keyword, { exact: true }).count();
    if (!hit) throw new Error("搜不到药剂 " + keyword);
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
