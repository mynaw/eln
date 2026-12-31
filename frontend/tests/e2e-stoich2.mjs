import { chromium } from 'playwright';
import { execFileSync } from 'child_process';
import { fileURLToPath } from 'node:url';

const BASE = 'http://127.0.0.1:8767';
const PY = 'C:/Users/super/miniconda3/python.exe';
const DB = process.env.ELN_TEST_DB ||
  fileURLToPath(new URL('../../_test/eln_e2e.db', import.meta.url));
const getComps = async () => (await (await fetch(`${BASE}/api/reactions/3`)).json()).comps;
const reset = () => execFileSync(PY, ['-c',
  `import sqlite3;c=sqlite3.connect(r'${DB}');` +
  `c.execute('update reaction_components set amount=6,mw=112.06 where id=17');` +
  `c.execute('update reaction_components set amount=0.86,mw=132.14,equivalents=0.1 where id=18');` +
  `c.execute('update reaction_components set amount=21,mw=98 where id=19');` +
  `c.commit();c.close()`]);

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));

  // ===== 测试1：改非基准行(18)的分子量 → 本行用量重算 =====
  await page.goto(`${BASE}/#/reaction/3`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1000);
  const row18 = page.locator('tbody tr').nth(1); // 催化剂 id=18
  const mwBtn = row18.locator('button[title="点击输入摩尔质量"]');
  await mwBtn.click();
  await page.waitForTimeout(200);
  const mwInput = page.locator('input[placeholder="手动输入"]');
  await mwInput.fill('264.28'); // 分子量翻倍
  await mwInput.press('Enter');
  await page.waitForTimeout(1200);
  let comps = await getComps();
  const r18 = comps.find(c => c.id === 18);
  // 基准 mmol 不变(53.54)，0.1eq → 5.354mmol × 264.28 = 1.41g（原0.86g）
  const mwOk = r18 && Math.abs(r18.amount - 1.42) < 0.1;
  console.log(`改分子量→用量重算: ${mwOk ? 'OK' : 'FAIL'} (id18 amount=${r18?.amount}, mw=${r18?.mw})`);

  // ===== 测试2：改非基准行(18)的当量 → 本行用量重算 =====
  reset();
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForTimeout(1000);
  const row18b = page.locator('tbody tr').nth(1);
  const eqBtn = row18b.locator('button[title="点击可改当量"]');
  await eqBtn.click();
  await page.waitForTimeout(200);
  const eqInput = page.locator('input[placeholder="当量"]');
  await eqInput.fill('0.2'); // 0.1→0.2 翻倍
  await eqInput.press('Enter');
  await page.waitForTimeout(1200);
  comps = await getComps();
  const r18b = comps.find(c => c.id === 18);
  // 基准 53.54mmol × 0.2eq × 132.14 = 1.42g（初始 0.86g 非精确值，按新当量精确重算）
  const eqOk = r18b && Math.abs(r18b.amount - 1.42) < 0.1;
  console.log(`改当量→用量重算: ${eqOk ? 'OK' : 'FAIL'} (id18 amount=${r18b?.amount}, eq=${r18b?.equivalents})`);

  console.log('页面错误:', errors.length ? errors : '无');
  reset();
  console.log('已恢复测试数据');
  await browser.close();
  process.exit(mwOk && eqOk ? 0 : 1);
})().catch(e => { console.error('ERR', e); process.exit(1); });
