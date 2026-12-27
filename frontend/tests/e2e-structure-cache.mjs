// 结构图 ETag 必须随 molfile 内容变化：保存结构后不能因 304 继续显示旧占位图
// 药剂 ID 从 API 动态获取，不硬编码旧种子库编号
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1200, height: 800 } })).newPage();

try {
  const samples = await (await p.request.get(`${BASE}/api/samples`)).json();
  const sid = samples[0]?.id;
  if (!sid) throw new Error("当前库没有药剂");

  await step(`同一药剂(${sid})，molfile 变化后 ETag 改变（不会被 304 卡住旧图）`, async () => {
    const url = `${BASE}/api/structure/sample/${sid}.svg?w=560&h=400`;
    // 第一次请求拿 ETag
    const first = await p.request.get(url);
    if (first.status() !== 200) throw new Error("首次请求失败 " + first.status());
    const oldTag = first.headers()["etag"];
    const oldBody = await first.body();

    // 用带旧 ETag 条件请求：内容没变时应 304
    const same = await p.request.get(url, { headers: { "If-None-Match": oldTag } });
    if (same.status() !== 304) throw new Error("内容未变却不是 304：" + same.status());

    // 改 molfile（模拟保存结构），ETag 应变，带旧 ETag 应返回 200 新内容
    const patched = await p.request.post(`${BASE}/api/samples/${sid}/structure`, {
      data: { source: "OC[C@H]1O[C@H](O)[C@@H](O)[C@H](O)[C@@H]1O" },
    });
    if (patched.status() !== 200) throw new Error("写结构失败 " + patched.status());
    const after = await p.request.get(url, { headers: { "If-None-Match": oldTag } });
    if (after.status() !== 200) throw new Error("内容变了却仍 304：" + after.status());
    const newTag = after.headers()["etag"];
    if (newTag === oldTag) throw new Error("ETag 没变");
    if ((await after.body()).length === oldBody.length) throw new Error("内容没变");
  });

  await step("前端结构图正常加载（naturalWidth > 0）", async () => {
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=结构式", { timeout: 20000 });
    const img = p.locator("section").filter({ hasText: "结构式" }).locator("img").first();
    await img.waitFor({ timeout: 10000 });
    const ok = await img.evaluate((e) => e.complete && e.naturalWidth > 0);
    if (!ok) throw new Error("图片没加载成功");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
