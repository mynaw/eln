// CAS 转结构 + 日历（记录时间）：编辑框回填 SMILES、月历点条目打开记录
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

try {
  await step("新建药剂里 CAS 查结构回填 SMILES", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await p.locator("section button", { hasText: "新建" }).first().click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.waitFor();
    // CAS 输入框
    const casInput = dlg.locator("input[placeholder='如 64-17-5']");
    await casInput.fill("64-17-5");
    await dlg.getByRole("button", { name: "查结构" }).click();
    await p.waitForSelector("text=已解析", { timeout: 20000 });
    const smi = await dlg.locator("textarea").first().inputValue();
    if (!smi.includes("CCO")) throw new Error("SMILES 没回填：" + smi);
    await p.keyboard.press("Escape");
  });

  await step("侧栏日历能打开并显示月历", async () => {
    await p.getByRole("button", { name: "日历" }).click();
    await p.waitForSelector("text=年", { timeout: 15000 });
    await p.waitForTimeout(600);
    // 月历里有记录条目（测试库 2026-11-06 有尿嘧啶）
    const hit = await p.getByText("尿嘧啶", { exact: true }).count();
    if (!hit) throw new Error("日历里没看到记录条目");
  });

  await step("点日历条目打开对应记录", async () => {
    const dlg = p.locator(".fixed.inset-0");
    if (!await dlg.getByText("尿嘧啶", { exact: true }).count()) {
      // 当前月可能没记录，往前翻月找历史（测试库记录在 2026-11）
      for (let i = 0; i < 3; i++) {
        await dlg.locator("button[title='上个月']").click();
        await p.waitForTimeout(500);
        if (await dlg.getByText("尿嘧啶", { exact: true }).count()) break;
      }
    }
    await dlg.getByText("尿嘧啶", { exact: true }).first().click();
    await p.waitForTimeout(500);
    const body = await p.locator("body").innerText();
    if (!body.includes("记录时间")) throw new Error("没打开记录详情");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
