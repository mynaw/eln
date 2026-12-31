// 药剂分类：主类别单选（GB/T 37885）+ 功能标签多选，列表/详情展示与持久化
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });

const openEdit = async () => {
  await p.getByText("六甲基二硅氮烷", { exact: true }).first().click();
  await p.waitForSelector("text=分类 / 功能", { timeout: 15000 });
  await p.getByRole("button", { name: "编辑" }).first().click();
  await p.locator('[data-testid="sample-tab-class"]').click();
  await p.waitForSelector('[data-testid="sample-main-category"]', { timeout: 10000 });
};
const check = async (name) => {
  const box = p.locator("label", { hasText: name }).locator('input[type="checkbox"]').first();
  await box.check();
};
const uncheck = async (name) => {
  const box = p.locator("label", { hasText: name }).locator('input[type="checkbox"]').first();
  await box.uncheck();
};

try {
  await p.goto(`${BASE}/#/sample/2`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=分类 / 功能", { timeout: 20000 });

  await step("编辑框有药剂主类别单选与功能标签多选", async () => {
    await p.getByRole("button", { name: "编辑" }).first().click();
    await p.locator('[data-testid="sample-tab-class"]').click();
    await p.waitForSelector('[data-testid="sample-main-category"]', { timeout: 10000 });
    const opts = await p.locator('[data-testid="sample-main-category"] option').allInnerTexts();
    if (!opts.includes("基础有机化学试剂") || !opts.includes("专用化学试剂")) {
      throw new Error("主类别选项不对：" + JSON.stringify(opts));
    }
    const boxes = await p.locator('input[type="checkbox"]').count();
    if (boxes < 20) throw new Error("功能标签复选框不足：" + boxes);
  });

  await step("选择主类别与功能标签并保存", async () => {
    await p.locator('[data-testid="sample-main-category"]').selectOption("基础有机化学试剂");
    await check("碱");
    await check("干燥剂");
    await p.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(700);
    const d = await (await p.request.get(`${BASE}/api/samples/2`)).json();
    const tags = String(d.record.roles || "").split(",").filter(Boolean);
    if (!tags.includes("基础有机化学试剂") || !tags.includes("碱") || !tags.includes("干燥剂")) {
      throw new Error("保存后 roles 不对：" + d.record.roles);
    }
    if (tags[0] !== "基础有机化学试剂") throw new Error("主类别应在首位：" + d.record.roles);
  });

  await step("详情与列表显示分类/功能", async () => {
    const txt = await p.locator("dl").first().innerText();
    if (!txt.includes("基础有机化学试剂") || !txt.includes("碱")) {
      throw new Error("详情未显示分类：" + txt.slice(0, 160));
    }
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await p.waitForTimeout(400);
    const chip = p.locator("span.text-accent", { hasText: "基础有机化学试剂" });
    if (await chip.count() === 0) throw new Error("列表里没看到分类标签");
  });

  await step("主类别可改选（单选），功能标签可取消", async () => {
    await openEdit();
    await p.locator('[data-testid="sample-main-category"]').selectOption("专用化学试剂");
    await uncheck("干燥剂");
    await p.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(700);
    const d = await (await p.request.get(`${BASE}/api/samples/2`)).json();
    const tags = String(d.record.roles || "").split(",").filter(Boolean);
    if (tags.filter((t) => ["基础有机化学试剂", "专用化学试剂"].includes(t)).length !== 1
        || !tags.includes("专用化学试剂")) {
      throw new Error("主类别不是单选：" + d.record.roles);
    }
    if (tags.includes("干燥剂") || !tags.includes("碱")) {
      throw new Error("功能标签修改未生效：" + d.record.roles);
    }
    // 还原为空，不影响种子数据
    await openEdit();
    await p.locator('[data-testid="sample-main-category"]').selectOption("");
    await uncheck("碱");
    await p.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(500);
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
