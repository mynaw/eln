// 标题旁保存状态点（红=未保存/绿=已保存）+ 导出菜单不被裁切
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const SHOT = "D:/workspace/Buddy/23_ELN2/_shots/e2e-savedot";
fs.mkdirSync(SHOT, { recursive: true });
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });

try {
  const rx = await (await fetch(`${BASE}/api/reactions`)).json();
  const rid = (Array.isArray(rx) ? rx[0]?.id : rx.items?.[0]?.id) || 1;
  await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
  const dot = p.locator("[data-testid='save-status-dot']");

  await step("默认状态点为绿色（已保存）且尺寸明显", async () => {
    await dot.waitFor({ timeout: 10000 });
    if (await dot.getAttribute("data-saved") !== "1") throw new Error("默认不是已保存");
    const cls = await dot.getAttribute("class") || "";
    if (!cls.includes("bg-emerald-500")) throw new Error("默认不是绿色：" + cls);
    const box = await dot.boundingBox();
    if (!box || box.width < 12 || box.height < 12) throw new Error("点太小：" + JSON.stringify(box));
  });

  await step("打开编辑对话框时变红（未保存），关闭后恢复绿色", async () => {
    await p.locator("main").getByRole("button", { name: "编辑", exact: true }).first().click();
    await dot.waitFor({ timeout: 5000 });
    if (await dot.getAttribute("data-saved") !== "0") throw new Error("编辑中未变红");
    if (!((await dot.getAttribute("class") || "").includes("bg-red-500"))) {
      throw new Error("编辑中不是红色");
    }
    await p.screenshot({ path: SHOT + "/editing_red.png" });
    await p.keyboard.press("Escape");
    await p.waitForTimeout(300);
    if (await dot.getAttribute("data-saved") !== "1") throw new Error("关闭编辑后未恢复绿色");
  });

  await step("只读可视化对话框（极性变化）不误报未保存", async () => {
    await p.locator("main").getByRole("button", { name: "极性变化", exact: true }).click();
    await p.waitForTimeout(400);
    if (await dot.getAttribute("data-saved") !== "1") throw new Error("只读对话框误标未保存");
    await p.keyboard.press("Escape");
  });

  await step("打开 Ketcher 结构编辑器状态点也变红，取消后恢复绿色", async () => {
    const sx = await (await fetch(`${BASE}/api/samples`)).json();
    const sid = Array.isArray(sx) ? sx[0]?.id : sx.items?.[0]?.id;
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await dot.waitFor({ timeout: 10000 });
    if (await dot.getAttribute("data-saved") !== "1") throw new Error("样品默认不是已保存");
    await p.locator("main").getByRole("button", { name: "画结构", exact: true }).first().click();
    await p.getByText("Ketcher 结构编辑器").waitFor({ timeout: 10000 });
    if (await dot.getAttribute("data-saved") !== "0") throw new Error("Ketcher 编辑中未变红");
    await p.locator(".fixed.inset-0").getByRole("button", { name: "取消", exact: true }).click();
    await p.waitForFunction(() => {
      const d = document.querySelector("[data-testid='save-status-dot']");
      return d && d.getAttribute("data-saved") === "1";
    }, { timeout: 5000 });
  });

  await step("导出菜单完整显示、不被详情栏裁切", async () => {
    const btns = p.locator("main").getByRole("button", { name: "导出", exact: true });
    const all = [];
    for (let i = 0; i < await btns.count(); i++) all.push(await btns.nth(i).boundingBox());
    const btn = btns.first();
    await btn.click();
    const btnBox = await btn.boundingBox();
    for (const text of ["PDF", "DOCX", "Markdown", "打印页（A4）", "标签 PDF"]) {
      const item = p.getByRole("button", { name: text, exact: true })
        .or(p.getByRole("link", { name: text, exact: true }));
      await item.first().waitFor({ state: "visible", timeout: 5000 });
      const box = await item.first().boundingBox();
      if (!box || Math.abs(box.x - (btnBox?.x ?? box.x)) > 12 || box.x + box.width > 1445) {
        throw new Error(text + " 位置异常/被裁切：" + JSON.stringify(box) +
                        " 按钮：" + JSON.stringify(btnBox) + " 全部导出按钮：" + JSON.stringify(all));
      }
    }
    await p.screenshot({ path: SHOT + "/export_menu.png" });
    await p.keyboard.press("Escape");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过 | console_errors=${errors.length}`);
if (errors.length) console.log("ERRORS:", errors.slice(0, 5));
process.exit(r.every(Boolean) && errors.length === 0 ? 0 : 1);
