// ELN 2.0 端到端测试：真浏览器、真服务、真数据库（跑在 _test 副本上）
// 运行：cd frontend && node tests/e2e.mjs
// 环境变量：BASE（默认 http://127.0.0.1:8766）、SHOT（截图目录）
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const SHOT = process.env.SHOT || "../_shots";
mkdirSync(SHOT, { recursive: true });

const results = [];
const step = async (name, fn) => {
  try {
    await fn();
    results.push(["PASS", name]);
    console.log(`PASS  ${name}`);
  } catch (e) {
    results.push(["FAIL", name, e.message]);
    console.log(`FAIL  ${name}\n      ${e.message}`);
    throw e;
  }
};

const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
page.on("dialog", (d) => d.accept());
page.on("pageerror", (e) => console.log("  [pageerror]", e.message));

try {
  await step("打开应用，列表有数据", async () => {
    await page.goto(BASE, { waitUntil: "networkidle" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await page.waitForSelector("text=E2E药剂", { state: "detached" }).catch(() => {});
    const rows = page.locator("section button").filter({ hasText: "·" });
    await page.waitForTimeout(600);
    const n = await page.locator("section >> text=条").first().textContent();
    if (!n || !/\d/.test(n)) throw new Error("没读到条数");
  });

  await step("新建药剂（SMILES 算分子式）", async () => {
    await page.locator("section button", { hasText: "新建" }).first().click();
    const dlg = page.locator(".fixed.inset-0");
    await dlg.waitFor();
    await dlg.locator("input").nth(0).fill("E2E药剂");
    await dlg.locator("input").nth(1).fill("E2E-01");
    await dlg.locator("textarea").nth(0).fill("CCO");
    await dlg.getByRole("button", { name: "保存" }).click();
    await page.waitForSelector("h1:has-text('E2E药剂')", { timeout: 10000 });
    await page.waitForSelector("text=C2H6O", { timeout: 10000 });
  });

  await step("编辑药剂并保存", async () => {
    await page.getByRole("button", { name: "编辑" }).click();
    const dlg = page.locator(".fixed.inset-0");
    await dlg.waitFor();
    const inputs = dlg.locator("input");
    await inputs.nth(4).fill("AR");           // 纯度
    await dlg.getByRole("button", { name: "保存" }).click();
    await page.waitForSelector("dd:has-text('AR')", { timeout: 10000 });
  });

  await step("定稿后变只读、解锁恢复", async () => {
    // 2026-12-30：药剂详情已隐藏定稿/签名/历史，定稿流程改在反应详情验证
    await page.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=关键信息", { timeout: 20000 });
    // 精确匹配按钮可见文本；非精确会误中 18 个 title 含「已定稿」的只读字段按钮
    await page.getByRole("button", { name: "定稿", exact: true }).first().click();
    await page.waitForSelector("text=已定稿", { timeout: 10000 });
    const editBtn = page.getByRole("button", { name: "编辑" });
    await page.waitForFunction(() => {
      const b = [...document.querySelectorAll("button")]
        .find((x) => (x.textContent || "").trim() === "编辑");
      return !!b && b.disabled;
    }, null, { timeout: 5000 }).catch(() => {});
    const editDisabled = await editBtn.isDisabled();
    if (!editDisabled) throw new Error("定稿后编辑按钮仍可用");
    await page.getByRole("button", { name: "解锁" }).click();
    await page.waitForSelector("text=已定稿", { state: "detached", timeout: 10000 });
  });

  await step("上传附件（三级目录）", async () => {
    // 药剂详情按用户要求隐藏了附件区，附件入口在反应详情
    await page.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=添加文件", { timeout: 20000 });
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "添加文件" }).click();
    const fc = await chooser;
    await fc.setFiles({
      name: "e2e-nmr.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("1H NMR test"),
    });
    await page.waitForSelector("text=e2e-nmr.txt", { timeout: 15000 });
    // 后续「画结构」等步骤针对药剂详情，切回去
    await page.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=画结构", { timeout: 15000 });
  });

  await step("加一条笔记块", async () => {
    await page.getByRole("button", { name: "记一笔" }).click();
    const dlg = page.locator(".fixed.inset-0");
    await dlg.waitFor();
    await dlg.locator("textarea").first().fill("## E2E 记录\n- 第一条\n- 第二条");
    await dlg.getByRole("button", { name: "保存" }).click();
    await page.waitForSelector("text=E2E 记录", { timeout: 10000 });
  });

  await step("Ketcher 编辑器能载入并回传", async () => {
    await page.getByRole("button", { name: "画结构" }).click();
    const frame = page.frameLocator('iframe[title="Ketcher"]');
    await frame.locator("body").waitFor({ timeout: 20000 });
    await page.waitForFunction(
      () => {
        const btn = [...document.querySelectorAll("button")].find((b) =>
          (b.textContent || "").includes("保存结构"),
        );
        return btn && !btn.disabled;
      },
      { timeout: 30000 },
    );
    await page.getByRole("button", { name: "保存结构" }).click();
    await page.waitForSelector("text=结构已更新", { timeout: 20000 });
  }).catch(() => {
    throw new Error("Ketcher 未就绪（若为首次构建，检查 ketcher/dist 是否存在）");
  });

  await step("导出菜单给出三种格式", async () => {
    await page.getByRole("button", { name: "导出", exact: true }).click();
    for (const label of ["PDF", "DOCX", "Markdown"]) {
      const btn = page.getByRole("button", { name: label, exact: true });
      if (!(await btn.count())) throw new Error(`${label} 按钮不存在`);
    }
    await page.keyboard.press("Escape");
    await page.waitForTimeout(200);
  });

  await page.screenshot({ path: `${SHOT}/e2e-sample.png`, fullPage: false });

  await step("删除记录", async () => {
    await page.locator("button[title='删除记录']").click();
    await page.waitForTimeout(1200);
    await page.waitForSelector("h1:has-text('E2E药剂')", { state: "detached", timeout: 10000 });
  });

  await step("反应详情可打开（读现有数据）", async () => {
    await page.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=反应组成", { timeout: 15000 });
  });
  await page.screenshot({ path: `${SHOT}/e2e-reaction.png` });
} finally {
  await browser.close();
}

const failed = results.filter((r) => r[0] === "FAIL");
console.log(`\n${results.length - failed.length}/${results.length} 通过`);
process.exit(failed.length ? 1 : 0);
