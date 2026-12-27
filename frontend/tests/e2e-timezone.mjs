// 显示时区切换：存储带偏移、旧数据兼容、按目标时区换算详情/日历
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
p.on("dialog", (d) => d.accept());

/** 读取详情底部的「记录时间 …」文本 */
const recordTimeText = async () => {
  const t = await p.locator("body").innerText();
  const m = t.match(/记录时间\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2})/);
  return m ? m[1] : "";
};

const openDisplayTab = async () => {
  await p.locator("button[title='设置']").click();
  await p.locator(".fixed.inset-0").getByRole("button", { name: "显示", exact: true }).click();
  await p.locator(".fixed.inset-0").getByRole("heading", { name: "显示时区" }).waitFor({ timeout: 10000 });
};

try {
  await step("默认跟随浏览器时区，旧记录原样显示", async () => {
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=记录时间", { timeout: 20000 });
    const t = await recordTimeText();
    if (!/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(t)) throw new Error("未找到记录时间：" + t);
  });

  await step("切换为 UTC 后详情时间按 UTC 换算", async () => {
    const before = await recordTimeText();
    await openDisplayTab();
    await p.locator(".fixed.inset-0").getByRole("combobox").first().selectOption("UTC");
    await p.waitForSelector("text=记录时间", { timeout: 20000 });
    const after = await recordTimeText();
    if (!after || after === before) throw new Error(`切换未生效：${before} -> ${after}`);
    // 本机为 +08:00，UTC 应早 8 小时
    const ms = Date.parse(after.replace(" ", "T") + "+00:00") - Date.parse(before.replace(" ", "T") + "+08:00");
    if (Math.abs(ms) > 60000) throw new Error(`UTC 换算不符：${before}(+08) vs ${after}(UTC)`);
  });

  await step("日历显示所用时区并接受 tz 参数", async () => {
    await p.locator("button[title='按月查看记录时间']").click();
    await p.locator(".fixed.inset-0").getByText("时区 UTC").waitFor({ timeout: 10000 });
    const res = await p.request.get(`${BASE}/api/calendar?year=2026&month=11&tz=UTC`);
    if (res.status() !== 200) throw new Error("calendar tz 请求失败：" + res.status());
  });

  await step("恢复跟随浏览器后时间回到原值", async () => {
    const utc = await recordTimeText();
    await p.locator(".fixed.inset-0").getByRole("button", { name: "关闭" }).last().click();
    await p.locator("button[title='设置']").click();
    await p.locator(".fixed.inset-0").getByRole("button", { name: "显示", exact: true }).click();
    await p.locator(".fixed.inset-0").getByRole("button", { name: "跟随浏览器" }).click();
    await p.waitForSelector("text=记录时间", { timeout: 20000 });
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=记录时间", { timeout: 20000 });
    const restored = await recordTimeText();
    if (restored === utc) throw new Error("恢复未生效：" + restored);
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
