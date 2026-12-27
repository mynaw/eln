// 收率行：角色 + 摩尔质量 + 质量 + 收率（后端按当量=1 基准行算）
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
  await step("收率行显示：角色/MW/质量/收率", async () => {
    await p.goto(`${BASE}/#/reaction/10`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应组成", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const row = card.locator("tbody tr").filter({ hasText: "收率" }).first();
    const tds = row.locator("td");
    if (await tds.count() < 4) throw new Error("收率行不是多格结构");
    const inputs = row.locator("input");
    if (await inputs.count() !== 2) throw new Error("应有 MW + 质量两个输入框");
  });

  await step("改质量 → 自动算出收率 47.5", async () => {
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const row = card.locator("tbody tr").filter({ hasText: "收率" }).first();
    const massInput = row.locator("input").nth(1);
    await massInput.fill("9.5");
    await massInput.press("Enter");
    await p.waitForTimeout(1200);
    const txt = await row.innerText();
    if (!txt.includes("47.5")) throw new Error("收率没算出 47.5：" + txt);
  });

  await step("角色下拉含「收率」选项", async () => {
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    await card.hover();
    const addBtn = card.getByRole("button", { name: "添加" });
    if (await addBtn.count()) {
      await addBtn.click();
      await p.waitForSelector("text=新建组分", { timeout: 5000 }).catch(() => undefined);
      const dlg = p.locator(".fixed.inset-0");
      const roleLabel = dlg.getByText("角色", { exact: true }).first();
      const sel = dlg.locator("select").first();
      await roleLabel.waitFor({ timeout: 5000 });
      const opts = await sel.locator("option").allInnerTexts();
      if (!opts.includes("收率")) throw new Error("角色下拉缺收率：" + opts);
      await p.keyboard.press("Escape");
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
