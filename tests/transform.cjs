// 합성 API 응답으로 체험 진입 조건과 재시도 상태를 실제 Chromium에서 검사한다.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:8765';
const scenario = {
  title: '검증된 변환 화면',
  steps: [{ q: { t: '메뉴 선택', e: '메뉴 고르기' }, opts: [
    { t: '커피 1000원', e: '커피 1000원', staff: false },
  ] }],
  final: { t: '결제하세요', e: '돈을 내세요' }, notes: [],
};
const checks = { numbers_ok: true, originals_ok: true, changed_numbers: [], dropped_numbers: [],
  originals_matched: 3, originals_total: 3 };

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
  try {
    const context = await browser.newContext();
    await context.route((url) => url.origin !== new URL(BASE).origin, route => route.abort());
    const page = await context.newPage();
    let reply = { scenario, checks };
    let fail = false;
    await page.route('**/api/transform', route => fail
      ? route.fulfill({ status: 502, json: { error: '다시 변환해 주세요.' } })
      : route.fulfill({ json: reply }));
    await page.goto(`${BASE}/transform.html`);
    assert.equal(await page.locator('#try').isDisabled(), true);
    console.log('✓ 검사 전 체험 버튼 비활성화');

    async function submit() {
      await page.locator('#raw').fill('메뉴 선택 커피 1000원 결제하세요');
      await page.locator('#go').click();
      await page.locator('#go').waitFor({ state: 'visible' });
      await page.waitForFunction(() => !document.querySelector('#go').disabled);
    }

    for (const invalid of [{ numbers_ok: false }, { originals_ok: false }, { originals_ok: undefined }]) {
      reply = { scenario, checks: { ...checks, ...invalid } };
      await submit();
      assert.equal(await page.locator('#try').isDisabled(), true);
      // 비활성화 속성만 지워도 이벤트 핸들러가 진입을 차단해야 한다.
      await page.locator('#try').evaluate(button => { button.disabled = false; button.click(); });
      assert.equal(new URL(page.url()).pathname, '/transform.html');
      assert.equal(await page.evaluate(() => sessionStorage.getItem('mwqr_custom')), null);
    }
    console.log('✓ 숫자·원문 검사 실패 또는 누락 시 체험 진입 차단');

    reply = { scenario, checks };
    await submit();
    assert.equal(await page.locator('#try').isEnabled(), true);
    fail = true;
    await submit();
    assert.equal(await page.locator('#try').isDisabled(), true);
    await page.locator('#try').evaluate(button => { button.disabled = false; button.click(); });
    assert.equal(await page.evaluate(() => sessionStorage.getItem('mwqr_custom')), null);
    assert.match(await page.locator('#status').innerText(), /다시 변환/);
    console.log('✓ 성공 뒤 재시도 실패 시 이전 결과 사용 차단');

    fail = false;
    await submit();
    await page.locator('#raw').fill('짧음');
    await page.locator('#go').click();
    assert.equal(await page.locator('#try').isDisabled(), true);
    console.log('✓ 입력 오류가 난 재시도도 이전 결과 초기화');

    for (const storedChecks of [null, { ...checks, numbers_ok: false }, { ...checks, originals_ok: false }]) {
      await page.evaluate(saved => sessionStorage.setItem('mwqr_custom', JSON.stringify(saved)),
        { scenario, checks: storedChecks });
      await page.goto(`${BASE}/kiosk.html?custom=1`);
      await page.locator('#tabs button').first().waitFor();
      assert.doesNotMatch(await page.locator('#tabs').innerText(), /검증된 변환 화면/);
    }
    console.log('✓ 검사를 통과하지 않은 저장 결과로 키오스크 직접 진입 차단');

    await page.goto(`${BASE}/transform.html`);
    await submit();
    await page.locator('#try').click();
    await page.waitForURL('**/kiosk.html?custom=1');
    await page.getByRole('button', { name: /검증된 변환 화면/ }).waitFor();
    const saved = await page.evaluate(() => JSON.parse(sessionStorage.getItem('mwqr_custom')));
    assert.deepEqual(saved.checks, checks);
    assert.deepEqual(saved.scenario, scenario);
    console.log('✓ 검사를 통과한 결과 저장 및 키오스크 진입');
    await context.close();
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
