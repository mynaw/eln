// 设置 → 网页：开关能起/停服务，地址可见可复制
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
  await step("设置里有网页标签且默认未开启", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await p.locator("button[title='设置']").click();
    await p.waitForSelector("text=打印与标签", { timeout: 15000 });
    await p.getByRole("button", { name: "网页", exact: true }).click();
    await p.waitForTimeout(300);
    const t = await p.locator(".fixed.inset-0").innerText();
    if (!t.includes("网页服务未开启")) throw new Error("没显示未开启状态：" + t.slice(0, 120));
  });

  await step("点开启网页后显示地址", async () => {
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByRole("button", { name: "开启网页" }).click();
    await p.waitForSelector("text=网页服务运行中", { timeout: 20000 });
    const link = dlg.locator("a[target=_blank]").first();
    const href = await link.getAttribute("href");
    if (!href || !href.startsWith("http://127.0.0.1:")) throw new Error("地址不对：" + href);
    const res = await p.request.get(href);
    if (res.status() !== 200) throw new Error("网页打不开，HTTP " + res.status());
  });

  await step("点关闭网页后回到未开启", async () => {
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByRole("button", { name: "关闭网页服务" }).click();
    await p.waitForSelector("text=网页服务未开启", { timeout: 15000 });
  });

  await p.keyboard.press("Escape");
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
