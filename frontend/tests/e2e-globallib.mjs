// 双库计数与联动：全部视图计数与 API 一致；选中药剂库后药剂按库过滤，
// 切到反应 tab 自动复位到全部反应；提示文案不再宣称「药剂全局库」。
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();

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
  const reactions = await (await p.request.get(`${BASE}/api/reactions`)).json();
  const colls = (await (await p.request.get(`${BASE}/api/collections`)).json()).items || [];
  const totalSamples = samples.length;
  const totalReactions = reactions.length;
  const sampleLib = colls.find((c) => c.kind === "sample" && !c.is_default && c.samples > 0);

  await step(`全部视图下药剂(${totalSamples})与反应(${totalReactions})计数一致`, async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all-samples"]', { timeout: 20000 });
    await p.waitForTimeout(500);
    const sn = await sampleCount();
    if (sn !== totalSamples) throw new Error(`期望 ${totalSamples} 条药剂，实际 ${sn}`);
    const rn = await reactionCount();
    if (rn !== totalReactions) throw new Error(`期望 ${totalReactions} 条反应，实际 ${rn}`);
  });

  await step("列表显示双库独立管理提示（无旧全局库说明）", async () => {
    const t = await p.locator("body").innerText();
    if (!t.includes("药剂库与反应库独立管理")) throw new Error("没看到双库说明");
    if (t.includes("药剂为全局库")) throw new Error("仍显示旧全局库文案");
  });

  if (sampleLib) {
    const keyword = (await (await p.request.get(
      `${BASE}/api/samples?collection=${sampleLib.id}`)).json())[0]?.name || "";
    await step(`选中药剂库「${sampleLib.name}」后药剂按库过滤(${sampleLib.samples})，切反应 tab 复位全库`, async () => {
      await p.locator('aside [role="button"]').filter({ hasText: sampleLib.name }).first().click();
      await p.waitForTimeout(700);
      const sn = await sampleCount();
      if (sn !== sampleLib.samples) throw new Error(`药剂应为 ${sampleLib.samples}，实际 ${sn}`);
      await p.getByRole("button", { name: /^反应/ }).first().click();
      await p.waitForTimeout(500);
      const rn = await reactionCount();
      if (rn !== totalReactions) throw new Error(`切 tab 后反应应为 ${totalReactions}，实际 ${rn}`);
    });
    if (keyword) {
      await step(`文本检索「${keyword}」命中药剂`, async () => {
        await p.getByRole("button", { name: /^药剂/ }).first().click();
        await p.waitForTimeout(300);
        await p.locator("input[placeholder]").first().fill(keyword);
        await p.waitForTimeout(700);
        if (!(await p.getByText(keyword, { exact: true }).count())) throw new Error("搜不到药剂 " + keyword);
      });
    }
  }
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
