// 账户与管理员：单用户 → 开启账户 → 管理员建子账号 → 隔离 → 重置/删除 → 关闭账户
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try {
    await f();
    console.log("PASS ", n);
    r.push(1);
  } catch (e) {
    console.log("FAIL ", n, "\n  ", e.message);
    r.push(0);
    throw e;
  }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const ctx = await b.newContext({ viewport: { width: 1400, height: 940 } });
const p = await ctx.newPage();
p.on("dialog", (d) => d.accept());

const dlg = () => p.locator(".fixed.inset-0");

async function openAccountTab() {
  await p.locator("button[title='设置']").click();
  await p.waitForSelector("text=打印与标签", { timeout: 15000 });
  await p.getByRole("button", { name: "账户", exact: true }).click();
  await p.waitForTimeout(300);
}

async function login(name, pwd) {
  await p.waitForSelector("text=电子实验记录本", { timeout: 20000 });
  const sel = p.locator("select").first();
  if (await sel.count()) await sel.selectOption({ label: name });
  else await p.locator("input").first().fill(name);
  await p.locator("input[type=password]").first().fill(pwd);
  await p.getByRole("button", { name: "登录" }).click();
  await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 25000 });
}

async function logout() {
  await p.getByRole("button", { name: "退出" }).click();
  await p.waitForSelector("text=电子实验记录本", { timeout: 20000 });
}

try {
  await step("单用户模式下设置里能开启账户并创建管理员", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await openAccountTab();
    const t = await dlg().innerText();
    if (!t.includes("单用户模式")) throw new Error("没显示单用户模式：" + t.slice(0, 120));
    const inputs = dlg().locator("input");
    await inputs.nth(0).fill("admin");
    await inputs.nth(1).fill("pass1234");
    await inputs.nth(2).fill("pass1234");
    await dlg().getByRole("button", { name: "开启账户模式" }).click();
    await p.waitForSelector("text=电子实验记录本", { timeout: 25000 });
  });

  await step("管理员登录后顶部有管理员标记", async () => {
    await login("admin", "pass1234");
    const badge = await p.locator("header, div").filter({ hasText: "管理员" }).count();
    if (!badge) throw new Error("没看到管理员标记");
  });

  await step("管理员能新建子账号", async () => {
    await openAccountTab();
    await dlg().getByRole("button", { name: "新建子账号" }).click();
    const inputs = dlg().locator("input");
    const n = await inputs.count();
    await inputs.nth(n - 3).fill("lab1");
    await inputs.nth(n - 2).fill("pass1234");
    await inputs.nth(n - 1).fill("0");
    await dlg().getByRole("button", { name: "创建", exact: true }).click();
    await dlg().locator("td", { hasText: "lab1" }).first().waitFor({ timeout: 15000 });
    await p.keyboard.press("Escape");
    await p.waitForTimeout(300);
  });

  await step("子账号登录只看得到自己那一套", async () => {
    await logout();
    await login("lab1", "pass1234");
    await openAccountTab();
    const t = await dlg().innerText();
    if (!t.includes("子账号")) throw new Error("没显示子账号身份");
    if (t.includes("新建子账号")) throw new Error("子账号不该看到新建入口");
    await p.keyboard.press("Escape");
    await p.waitForTimeout(200);

    await p.locator("section button", { hasText: "新建" }).first().click();
    await dlg().waitFor();
    await dlg().locator("input").nth(0).fill("E2E-LAB");
    await dlg().getByRole("button", { name: "保存" }).click();
    await p.waitForSelector("text=E2E-LAB", { timeout: 20000 });
  });

  await step("管理员看不到子账号的数据（库是分开的）", async () => {
    await logout();
    await login("admin", "pass1234");
    await p.waitForTimeout(1200);
    if (await p.locator("text=E2E-LAB").count()) throw new Error("admin 看到了 lab1 的样品");
  });

  await step("管理员重置子账号密码后，新密码生效", async () => {
    await openAccountTab();
    const row = dlg().locator("tr", { hasText: "lab1" }).first();
    await row.getByRole("button", { name: "重置密码" }).click();
    await dlg().locator("input[type=password]").last().fill("newpass1");
    await dlg().getByRole("button", { name: "确定" }).click();
    await p.waitForTimeout(800);
    await p.keyboard.press("Escape");
    await p.waitForTimeout(200);

    await logout();
    await p.locator("select").first().selectOption({ label: "lab1" });
    await p.locator("input[type=password]").first().fill("newpass1");
    await p.getByRole("button", { name: "登录" }).click();
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 25000 });
  });

  await step("管理员删除子账号后无法再登录", async () => {
    await logout();
    await login("admin", "pass1234");
    await openAccountTab();
    const row = dlg().locator("tr", { hasText: "lab1" }).first();
    await row.locator("button[title='删除账户']").click();
    await p.waitForTimeout(900);
    if (await dlg().locator("td", { hasText: "lab1" }).count()) {
      throw new Error("lab1 还在表里");
    }
    await p.keyboard.press("Escape");
    await p.waitForTimeout(200);
    await logout();
    const sel = p.locator("select").first();
    const opts = await sel.locator("option").allTextContents();
    if (opts.includes("lab1")) throw new Error("登录列表里还有 lab1");
  });

  await step("关闭账户模式回到单用户", async () => {
    await login("admin", "pass1234");
    await openAccountTab();
    await dlg().getByRole("button", { name: "关闭账户模式" }).click();
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 25000 });
    await p.waitForTimeout(800);
    if (await p.getByRole("button", { name: "登录" }).count()) {
      throw new Error("关闭后还在要求登录");
    }
    const st = await (await p.request.get(`${BASE}/api/auth/status`)).json();
    if (st.enabled) throw new Error("后端还在账户模式");
  });

  await p.screenshot({ path: "../_shots/accounts_done.png" });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
