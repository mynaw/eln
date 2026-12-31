import { chromium } from 'playwright';

const BASE = 'http://127.0.0.1:8767';
const getComps = async () => {
  const r = await fetch(`${BASE}/api/reactions/3`);
  const d = await r.json();
  return d.comps;
};

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${BASE}/#/reaction/3`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1200);

  console.log('=== 打开反应3 ===');
  console.log('页面错误:', errors.length ? errors : '无');
  const body = await page.locator('body').innerText();
  console.log('含反应组成:', body.includes('反应组成') ? 'YES' : 'NO');

  const b0 = await getComps();
  console.log('改前:', JSON.stringify(b0.map(c => [c.id, c.amount, c.equivalents])));

  const amountBtn = page.locator('button[title*="点击可改，回车重算其它行"]').first();
  const n = await amountBtn.count();
  console.log('用量按钮数:', n);
  if (n === 0) { console.log('FAIL: 用量按钮不存在'); await browser.close(); process.exit(1); }

  await amountBtn.click();
  await page.waitForTimeout(300);
  const input = page.locator('input[placeholder="0.56 g"]');
  console.log('输入框出现:', await input.count());
  await input.fill('12 g');
  await input.press('Enter');
  await page.waitForTimeout(1500);

  const b1 = await getComps();
  const pick = (id) => b1.find(c => c.id === id);
  console.log('改后:', JSON.stringify(b1.map(c => [c.id, c.amount, c.equivalents])));

  const r17 = pick(17), r18 = pick(18), r19 = pick(19);
  // 基准 6→12g，翻倍；0.1eq 与 3eq 用量应翻倍
  // 基准 mmol = 12g/112.06 = 107.1 mmol；0.1eq×132.14 = 1.42g；3eq×98 = 31.48g
  const okBase = r17 && Math.abs(r17.amount - 12) < 0.01;
  const ok18 = r18 && Math.abs(r18.amount - 1.42) < 0.1;
  const ok19 = r19 && Math.abs(r19.amount - 31.48) < 0.5;
  console.log(`结果: 基准12g=${okBase ? 'OK' : 'FAIL ' + r17?.amount} | 0.1eq=${ok18 ? 'OK' : 'FAIL ' + r18?.amount} | 3eq=${ok19 ? 'OK' : 'FAIL ' + r19?.amount}`);

  // 恢复
  await fetch(`${BASE}/api/reactions/3`, { method: 'GET' });
  const { execFileSync } = await import('child_process');
  const { fileURLToPath } = await import('node:url');
  const DB = process.env.ELN_TEST_DB ||
    fileURLToPath(new URL('../../_test/eln_e2e.db', import.meta.url));
  execFileSync('C:/Users/super/miniconda3/python.exe', ['-c',
    `import sqlite3;c=sqlite3.connect(r'${DB}');` +
    `c.execute('update reaction_components set amount=6 where id=17');` +
    `c.execute('update reaction_components set amount=0.86 where id=18');` +
    `c.execute('update reaction_components set amount=21 where id=19');` +
    `c.commit();c.close()`]);
  console.log('已恢复测试数据');

  await browser.close();
  process.exit(okBase && ok18 && ok19 ? 0 : 1);
})().catch(e => { console.error('ERR', e); process.exit(1); });
