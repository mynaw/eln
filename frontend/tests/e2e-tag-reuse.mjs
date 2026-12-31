// 标签复用：添加标签时列出已有标签，点击已有标签直接沿用原颜色添加；输入可筛选
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const results = [];
const step = async (name, fn) => {
  try { await fn(); results.push(true); console.log("PASS  " + name); }
  catch (e) { results.push(false); console.log("FAIL  " + name + " " + e.message); throw e; }
};

const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
const errs = [];
page.on("pageerror", (e) => errs.push(e.message));
page.on("console", (m) => { if (m.type() === "error") errs.push(m.text().slice(0, 160)); });

let origTags1 = null, origTags2 = null, other = null;
try {
  // 自包含夹具：把「成功」「失败」放在别的反应上，避免被当前记录排除；测完还原
  origTags1 = (await (await page.request.get(`${BASE}/api/reactions/1`)).json()).record.tags;
  const others = await (await page.request.get(`${BASE}/api/reactions?collection=all`)).json();
  other = others.find((x) => x.id !== 1) || others[0];
  origTags2 = (await (await page.request.get(`${BASE}/api/reactions/${other.id}`)).json()).record.tags;
  const tags = [
    { name: "成功", color: "#22c55e" },
    { name: "失败", color: "#ef4444" },
  ];
  await page.request.patch(`${BASE}/api/reactions/1`, { data: { tags: [] } });
  await page.request.patch(`${BASE}/api/reactions/${other.id}`, { data: { tags } });

  await step("打开反应详情并展开标签编辑，出现已有标签建议", async () => {
    await page.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await page.waitForTimeout(800);
    await page.getByTitle("添加标签").click();
    await page.locator("[data-testid='tag-suggestions']").waitFor({ timeout: 5000 });
    const txt = await page.locator("[data-testid='tag-suggestions']").innerText();
    if (!txt.includes("已有标签") || !txt.includes("失败") || !txt.includes("成功")) {
      throw new Error("建议列表缺少已有标签：" + txt);
    }
  });

  await step("输入关键词筛选已有标签", async () => {
    await page.getByPlaceholder("标签名").fill("失");
    await page.waitForTimeout(200);
    const box = page.locator("[data-testid='tag-suggestions']");
    const txt = await box.innerText();
    if (!txt.includes("失败") || txt.includes("成功")) {
      throw new Error("筛选结果不对：" + txt);
    }
    await page.getByPlaceholder("标签名").fill("");
  });

  await step("点击已有标签直接添加并沿用其颜色", async () => {
    await page.getByTitle("选择已有标签「失败」").click();
    await page.waitForTimeout(900);
    const chip = page.getByText("失败").first();
    await chip.waitFor({ timeout: 5000 });
    const style = await chip.evaluate((e) => e.getAttribute("style") || "");
    if (!style.includes("239, 68, 68") && !style.includes("#ef4444")) {
      throw new Error("没有沿用已有标签颜色：" + style);
    }
    // 选择后编辑行关闭
    if (await page.getByPlaceholder("标签名").count() !== 0) {
      throw new Error("选择已有标签后编辑行应关闭");
    }
  });

  await step("刷新后沿用颜色的标签仍保留", async () => {
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForTimeout(800);
    const chip = page.getByText("失败").first();
    await chip.waitFor({ timeout: 5000 });
    const style = await chip.evaluate((e) => e.getAttribute("style") || "");
    if (!style.includes("239, 68, 68") && !style.includes("#ef4444")) {
      throw new Error("刷新后颜色丢失：" + style);
    }
  });

  await step("再展开时已存在的标签不再出现在建议里", async () => {
    await page.getByTitle("添加标签").click();
    await page.waitForTimeout(600);
    const box = page.locator("[data-testid='tag-suggestions']");
    if (await box.count()) {
      const txt = await box.innerText();
      if (txt.includes("失败")) throw new Error("已带标签仍出现在建议里：" + txt);
    }
    await page.getByTitle("取消").click();
  });
} finally {
  if (origTags1 !== null) {
    await page.request.patch(`${BASE}/api/reactions/1`, { data: { tags: origTags1 } }).catch(() => {});
  }
  if (origTags2 !== null) {
    if (other) await page.request.patch(`${BASE}/api/reactions/${other.id}`, { data: { tags: origTags2 } }).catch(() => {});
  }
  await browser.close();
}

console.log(`\n${results.filter(Boolean).length}/${results.length} 通过`);
console.log("console_errors:", errs.length ? errs : 0);
process.exitCode = results.every(Boolean) && errs.length === 0 ? 0 : 1;
