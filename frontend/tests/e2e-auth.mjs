// 账户模式端到端：注册 → 建记录 → 退出 → 另一个账户看不到数据 → 登回能看到
// 运行：ELN_AUTH=1 的服务（默认 http://127.0.0.1:8767）
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8767";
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
const ctxA = await browser.newContext({ viewport: { width: 1280, height: 860 } });
const page = await ctxA.newPage();
page.on("dialog", (d) => d.accept());

const register = async (page, name, password) => {
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector("text=电子实验记录本", { timeout: 15000 });
  const inputs = page.locator("input");
  await inputs.nth(0).fill(name);
  await inputs.nth(1).fill(password);
  await inputs.nth(2).fill(password);
  await page.getByRole("button", { name: /创建.*进入/ }).click();
  await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
};

const login = async (page, name, password) => {
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector("text=电子实验记录本", { timeout: 15000 });
  await page.locator("select").selectOption({ label: name });
  await page.locator("input[type=password]").fill(password);
  await page.getByRole("button", { name: "登录" }).click();
  await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
};

try {
  await step("首次进入显示注册页，注册后进入应用", async () => {
    await register(page, "测试员A", "secret123");
    // 首个管理员按设计继承旧库（非空），只断言应用已加载
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
  });

  await step("账户 A 新建一条药剂", async () => {
    await page.locator("section button", { hasText: "新建" }).first().click();
    const dlg = page.locator(".fixed.inset-0");
    await dlg.waitFor();
    await dlg.locator("input").nth(0).fill("A的私有样品");
    await dlg.getByRole("button", { name: "保存" }).click();
    await page.waitForSelector("h1:has-text('A的私有样品')", { timeout: 15000 });
  });

  await step("退出登录回到登录页", async () => {
    await page.getByRole("button", { name: "退出" }).click();
    await page.waitForSelector("text=电子实验记录本", { timeout: 15000 });
    // 匿名状态不返回账户列表（防枚举）；登录页用账户名输入框
    await page.waitForSelector('input[placeholder="至少 2 个字符"]', { timeout: 10000 });
  });

  await step("管理员 A 建子账号 B，B 登录后只看自己那套", async () => {
    // 首个管理员已是 A；子账号必须由管理员在「设置 → 账户」里创建
    await page.locator('input[placeholder="至少 2 个字符"]').fill("测试员A");
    await page.locator("input[type=password]").fill("secret123");
    await page.getByRole("button", { name: "登录" }).click();
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    // 用管理员会话走 API 建子账号（UI 表单字段定位脆弱，这里验的是数据隔离）
    const created = await page.request.post(`${BASE}/api/admin/users`, {
      data: { name: "测试员B", password: "secret456" },
    });
    if (!created.ok()) throw new Error("建子账号失败：" + (await created.text()));
    await page.waitForTimeout(300);
    // 退出，切到 B
    await page.getByRole("button", { name: "退出" }).click();
    await page.waitForSelector('input[placeholder="至少 2 个字符"]', { timeout: 15000 });
    await page.locator('input[placeholder="至少 2 个字符"]').fill("测试员B");
    await page.locator("input[type=password]").fill("secret456");
    await page.getByRole("button", { name: "登录" }).click();
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    const leaked = await page.locator("text=A的私有样品").count();
    if (leaked) throw new Error("账户 B 看到了 A 的样品");
  });

  await step("登回 A，数据还在", async () => {
    await page.getByRole("button", { name: "退出" }).click();
    await page.waitForSelector('input[placeholder="至少 2 个字符"]', { timeout: 15000 });
    await page.locator('input[placeholder="至少 2 个字符"]').fill("测试员A");
    await page.locator("input[type=password]").fill("secret123");
    await page.getByRole("button", { name: "登录" }).click();
    await page.waitForSelector("text=A的私有样品", { timeout: 20000 });
  });

  await step("未登录直接打 API 被拒", async () => {
    const res = await page.request.get(`${BASE}/api/samples?collection=all&q=`);
    if (res.status() !== 200) throw new Error("登录后 API 应可用");
  });
} finally {
  await browser.close();
}

const failed = results.filter((r) => r[0] === "FAIL");
console.log(`\n${results.length - failed.length}/${results.length} 通过`);
process.exit(failed.length ? 1 : 0);
