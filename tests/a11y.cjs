// 접근성 자동 검사 (axe-core, WCAG 2.1 A·AA)
//   npm install --prefix /tmp/a11y --no-package-lock playwright@1.65.1 axe-core@4.14.1
//   uvicorn app.main:app --port 8765 &
//   NODE_PATH=/tmp/a11y/node_modules node tests/a11y.cjs
// 자동 검사는 접근성 문제의 일부만 찾는다. 실제 사용자 확인을 대신하지 않는다.
const fs = require('node:fs');
const { chromium } = require('playwright');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:8765';
const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const profile = (p) => Buffer.from(JSON.stringify(p)).toString('base64url');
const kiosk = (p) => `/kiosk.html?p=${profile(p)}`;

const targets = [
  ['첫 화면', '/'],
  ['AI 화면 변환', '/transform.html'],
  ['키오스크 (기본)', '/kiosk.html'],
  ['키오스크 (가장 큰 글씨 · 쉬운 말)', kiosk({ fs: 2.2, ez: true })],
  ['키오스크 (고대비 · 한 단계씩 · 음성 안내)', kiosk({ fs: 1.4, hc: true, st: true, vo: true })],
];

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
  let failed = 0;
  for (const [name, url] of targets) {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce' });
    await context.route((u) => u.origin !== new URL(BASE).origin, (route) => route.abort());
    const page = await context.newPage();
    const response = await page.goto(BASE + url, { waitUntil: 'load' });
    if (!response.ok()) throw new Error(`${url} 응답 ${response.status()}`);
    await page.waitForTimeout(800); // /api/scenarios 를 받아 화면을 그릴 시간
    await page.evaluate(axeSource);
    const { violations } = await page.evaluate(() =>
      window.axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] }));
    const found = violations.flatMap((v) => v.nodes.map((n) => `   ${v.id} | ${n.target.join(' ')} | ${n.any[0]?.message ?? v.help}`));
    console.log(`${found.length ? '✗' : '✓'} ${name}`);
    if (found.length) console.log(found.join('\n'));
    failed += found.length;
    if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}/${targets.findIndex((t) => t[0] === name)}.png` });
    await context.close();
  }
  await browser.close();
  if (failed) { console.error(`\n접근성 문제 ${failed}곳`); process.exitCode = 1; }
})();
