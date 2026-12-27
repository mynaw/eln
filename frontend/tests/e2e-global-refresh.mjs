// 全局刷新按钮：重载数据 + 强制结构图跳过缓存重新拉取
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
  await step("结构图响应为 no-cache（每次条件请求）", async () => {
    const resp = await p.request.get(`${BASE}/api/structure/sample/1.svg`);
    const cc = resp.headers()["cache-control"] || "";
    if (!cc.includes("no-cache")) throw new Error("缓存策略不对：" + cc);
    if (!resp.headers()["etag"]) throw new Error("缺 ETag");
  });

  await step("顶栏有全局刷新按钮", async () => {
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=结构式", { timeout: 20000 });
    if (!(await p.locator("button[title*='全局刷新']").count())) throw new Error("按钮不存在");
  });

  await step("点刷新后结构图 src 带 _r 参数（强制重载）", async () => {
    const img = p.locator("section").filter({ hasText: "结构式" }).locator("img").first();
    const before = await img.getAttribute("src");
    await p.locator("button[title*='全局刷新']").click();
    await p.waitForTimeout(800);
    const after = await img.getAttribute("src");
    if (!after.includes("_r=")) throw new Error("src 没加 cache-buster：" + after);
    if (after === before) throw new Error("src 没变化");
    const ok = await img.evaluate((e) => e.complete && e.naturalWidth > 0);
    if (!ok) throw new Error("刷新后图片没加载");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
