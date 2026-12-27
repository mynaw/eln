import { chromium } from 'playwright';
const BASE = 'http://127.0.0.1:8768';

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  // 自动接受 confirm 对话框
  page.on('dialog', d => d.accept());

  await page.goto(`${BASE}/#/reaction/16`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1000);

  const btn = page.locator('button[title*="复制为新实验分支"]');
  console.log('分支按钮数:', await btn.count());
  if (await btn.count() === 0) { console.log('FAIL: 无分支按钮'); await browser.close(); process.exit(1); }

  await btn.click();
  await page.waitForTimeout(1500);
  const hash = await page.evaluate(() => window.location.hash);
  console.log('点击后跳转:', hash);
  const body = await page.locator('body').innerText();
  console.log('含新编号 7-56-3:', body.includes('7-56-3') ? 'YES' : 'NO');
  console.log('含成功提示:', body.includes('已创建分支') ? 'YES' : 'NO');
  console.log('页面错误:', errors.length ? errors : '无');

  const ok = hash.includes('#/reaction/') && body.includes('7-56-3');
  await browser.close();
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
