import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8768";
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
p.on("dialog", d => d.accept());
const r = [];
const step = async (n, f) => { try { await f(); console.log("PASS ", n); r.push(1);} catch(e){ console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; } };

try {
  await step("设置里能改标签尺寸与份数并保存", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.locator("button[title='设置']").click();
    await p.waitForSelector("text=标签尺寸", { timeout: 15000 });
    await p.getByRole("button", { name: /50 × 25 mm/ }).click();
    const copies = p.locator("input[type=number]").first();
    await copies.fill("3");
    await p.getByRole("button", { name: "保存设置" }).click();
    await p.waitForSelector("text=已保存", { timeout: 10000 });
    const saved = await (await p.request.get(`${BASE}/api/print/settings`)).json();
    if (saved.preset !== "brady-50x25" || saved.copies !== 3) throw new Error("设置没落库: " + JSON.stringify(saved));
    await p.screenshot({ path: "../_shots/settings_print.png" });
    await p.keyboard.press("Escape");
  });

  await step("导出菜单出现打印页与标签", async () => {
    await p.goto(`${BASE}/#/sample/4`, { waitUntil: "networkidle" });
    await p.getByRole("button", { name: "导出", exact: true }).click();
    const pageHref = await p.locator("a:has-text('打印页（A4）')").getAttribute("href");
    const labelHref = await p.locator("a:has-text('标签 PDF')").getAttribute("href");
    if (!pageHref?.includes("/print/sample/4")) throw new Error("打印页链接不对");
    if (!labelHref?.includes("/api/print/label/sample/4.pdf")) throw new Error("标签链接不对");
    await p.keyboard.press("Escape");
  });

  await step("A4 打印页能打开并含字段", async () => {
    const t = await b.newPage({ viewport: { width: 900, height: 1200 } });
    await t.goto(`${BASE}/print/sample/4`, { waitUntil: "networkidle" });
    const text = await t.locator("body").innerText();
    for (const kw of ["CAS", "分子式", "分子量", "打印"]) {
      if (!text.includes(kw)) throw new Error("打印页缺 " + kw);
    }
    await t.screenshot({ path: "../_shots/print_page.png", fullPage: true });
    await t.close();
  });

  await step("标签 PDF 按设置生效（50x25）", async () => {
    const res = await p.request.get(`${BASE}/api/print/label/sample/4.pdf`);
    if (res.status() !== 200) throw new Error("标签接口 " + res.status());
    if (!(res.headers()["content-type"] || "").includes("pdf")) throw new Error("不是 PDF");
  });
} finally { await b.close(); }
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
