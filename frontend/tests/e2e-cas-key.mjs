// 登录页 CAS API Key 更新：格式提示、错误反馈、成功后自动加密提示
// 需要 ELN_AUTH=1 的服务；POST /api/cas-key 由 Playwright 拦截，绝不写真实配置。
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();

try {
  await step("登录页显示 CAS Key 区块与当前掩码", async () => {
    const st = await p.request.get(`${BASE}/api/cas-key/status`);
    if (st.status() !== 200) throw new Error("未登录访问 status 失败 " + st.status());
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.locator("[data-testid='login-cas-key-box']").waitFor({ timeout: 10000 });
    const mask = await p.locator("[data-testid='login-cas-key-box']").innerText();
    if (!mask.includes("当前：") || !mask.includes("...")) throw new Error("未显示当前掩码：" + mask);
  });

  await step("格式不对时在下方给出正确格式提示且禁用更新", async () => {
    await p.locator("[data-testid='login-cas-key']").fill("bad key with space");
    await p.locator("[data-testid='login-cas-key-format']").waitFor({ timeout: 5000 });
    const hint = await p.locator("[data-testid='login-cas-key-format']").innerText();
    if (!hint.includes("正确格式") || !hint.includes("commonchemistry.cas.org")) {
      throw new Error("格式提示不完整：" + hint);
    }
    if (!await p.locator("[data-testid='login-cas-key-save']").isDisabled()) {
      throw new Error("格式错误时更新按钮未禁用");
    }
  });

  await step("合法格式但官方校验失败时显示错误原因", async () => {
    await p.route("**/api/cas-key", async (route) => {
      await route.fulfill({ status: 400, contentType: "application/json",
        body: JSON.stringify({ detail: "Key 无效或已过期（CAS 官方返回 401）" }) });
    });
    await p.locator("[data-testid='login-cas-key']").fill("A".repeat(40));
    await p.locator("[data-testid='login-cas-key-save']").click();
    await p.locator("[data-testid='login-cas-key-error']").waitFor({ timeout: 5000 });
    const txt = await p.locator("[data-testid='login-cas-key-error']").innerText();
    if (!txt.includes("无效或已过期")) throw new Error("错误提示不对：" + txt);
    await p.unroute("**/api/cas-key");
  });

  await step("校验通过后提示已加密并清空明文输入", async () => {
    await p.route("**/api/cas-key", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json",
        body: JSON.stringify({ ok: true, masked: "NewK...End1",
          note: "校验通过，已用 DPAPI 加密保存到 data/cas_api.enc（仅本机当前用户可解）。" }) });
    });
    await p.locator("[data-testid='login-cas-key']").fill("NewK" + "123456" * 5 + "End1");
    await p.locator("[data-testid='login-cas-key-save']").click();
    await p.locator("[data-testid='login-cas-key-ok']").waitFor({ timeout: 5000 });
    const box = await p.locator("[data-testid='login-cas-key-box']").innerText();
    if (!box.includes("DPAPI") || !box.includes("NewK...End1")) throw new Error("成功提示不对：" + box);
    if (await p.locator("[data-testid='login-cas-key']").inputValue()) {
      throw new Error("成功后未清空明文输入");
    }
    await p.unroute("**/api/cas-key");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
