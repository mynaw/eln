import { chromium } from 'playwright';
import { execFileSync } from 'child_process';
import { fileURLToPath } from 'node:url';

const BASE = 'http://127.0.0.1:8767';
const PY = 'C:/Users/super/miniconda3/python.exe';
const DB = process.env.ELN_TEST_DB ||
  fileURLToPath(new URL('../../_test/eln_e2e.db', import.meta.url));
const getYield = async () => {
  const comps = (await (await fetch(`${BASE}/api/reactions/3`)).json()).comps;
  return comps.find(c => c.id === 78);
};

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${BASE}/#/reaction/3`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1000);

  const y0 = await getYield();
  console.log('收率行改前:', JSON.stringify(y0 && { mw: y0.mw, actual: y0.actual }));

  // 收率行：MW 输入框 placeholder="MW"，质量输入框 placeholder="质量 g"
  const mwInput = page.locator('input[placeholder="MW"]');
  const massInput = page.locator('input[placeholder="质量 g"]');
  console.log('MW输入框:', await mwInput.count(), '质量输入框:', await massInput.count());

  // 快速连改：先改 MW 回车，紧接着改质量回车（不等刷新）
  await mwInput.fill('250');
  await mwInput.press('Enter');
  await massInput.fill('2.5');       // 不等待，立即改质量
  await massInput.press('Enter');
  await page.waitForTimeout(1500);

  const y1 = await getYield();
  console.log('收率行改后:', JSON.stringify(y1 && { mw: y1.mw, actual: y1.actual }));

  // 竞态修复判据：MW=250 且质量=2.5 都应保留（旧 bug 会把 MW 覆盖回 200）
  const ok = y1 && Math.abs(y1.mw - 250) < 0.01 && Math.abs(y1.actual - 2.5) < 0.01;
  console.log(`快速连改两字段都保留: ${ok ? 'OK' : 'FAIL'}`);
  console.log('页面错误:', errors.length ? errors : '无');

  // 恢复并删除测试收率行
  execFileSync(PY, ['-c',
    `import sqlite3;c=sqlite3.connect(r'${DB}');` +
    `c.execute('delete from reaction_components where id=78');c.commit();c.close()`]);
  console.log('已清理测试收率行');
  await browser.close();
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('ERR', e); process.exit(1); });
