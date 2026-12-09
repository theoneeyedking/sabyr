/* eslint-disable no-console */
// Приёмка новых функций (флаги) на эмулированных телефонах через ПУБЛИЧНЫЙ адрес стенда.
//
//   STAGE_URL=https://….trycloudflare.com STAGE_KEY=… node e2e/features.js [ключ функции …]
//
// Для каждой функции: все флаги выключены → включается её флаг → сценарий функции на каждом устройстве
// (скриншоты «до» и «после») → флаг выключается, демо сбрасывается. Итог — FEATURE_OUT/results-<функции>.json и строка
// «работает / дефект» на устройство. Без аргументов идут все функции по порядку.
// ВНИМАНИЕ: скрипт выключает все флаги и сбрасывает демо — в день показа после настройки флагов не запускать.
//
// Переменные: FEATURE_DEVICES («iPhone SE,iPhone 15,Pixel 7»), FEATURE_OUT (каталог скриншотов),
//   FEATURE_CDP — адрес отладки настоящего Chrome на эмуляторе Android (устройство «Android Chrome»).
const fs = require('fs');
const path = require('path');
const { chromium, webkit, devices } = require('playwright');

const BASE = (process.env.STAGE_URL || 'http://localhost:18080').replace(/\/+$/, '');
const KEY = process.env.STAGE_KEY || '';
const OUT = process.env.FEATURE_OUT || path.join(__dirname, 'feature-shots');
const ALL = {
  'iPhone SE': { engine: webkit, profile: devices['iPhone SE'] },
  'iPhone 15': { engine: webkit, profile: devices['iPhone 15'] },
  'Pixel 7': { engine: chromium, profile: devices['Pixel 7'] },
};
const tid = (id) => `[data-testid="${id}"]`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function op(method, p, body) {
  for (let i = 0; ; i++) {
    try {
      const r = await fetch(BASE + p, {
        method, headers: { 'X-Stage-Key': KEY, 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(30000),
      });
      const d = await r.json().catch(() => null);
      if (!r.ok) { const e = new Error(`${method} ${p} → ${r.status} ${JSON.stringify(d)}`); e.status = r.status; throw e; }
      return d;
    } catch (e) {
      if (e.status || i >= 3) throw e;
      await sleep(1500);
    }
  }
}

function must(cond, text) { if (!cond) throw new Error(text); }

/** Вход по QR и переход к форме перевода; получатель сессии уже подставлен. */
async function openTransfer(page, code) {
  await page.goto(`${BASE}/demo/${code}`, { timeout: 90000 });
  await page.waitForSelector(tid('screen-home'), { timeout: 90000 });
}
const reasonTexts = (page) => page.$$eval(tid('reason'), (els) => els.map((e) => e.textContent.trim()));

// ---------------------------------------------------------------- функции
const FEATURES = {
  // B1. «Трубку положили»: пролог — во время звонка подтвердить нельзя; после звонка перевод ловит правило
  recent_call: {
    title: 'B1 «Трубку положили»', flags: ['recent_call'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      await op('POST', `/api/stage/${code}/call`, { on_call: true });
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
      await shot('before');                                      // идёт звонок — видно в форме перевода
      await op('POST', `/api/stage/${code}/call`, { on_call: false });   // «трубку положили»
      await sleep(1500);
      await page.fill(tid('input-amount'), '1500000');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('reasons'), { timeout: 60000 });
      await page.waitForSelector(tid('trusted-pending'), { timeout: 30000 });
      const texts = await reasonTexts(page);
      must(!(await page.$(tid('call-warning'))), 'плашка «Идёт звонок» осталась после конца звонка');
      const st = await op('GET', `/api/stage/${code}`);
      const first = st.pinned.transfer.risk.reasons[0];
      must(first.code === 'RECENT_CALL' && first.rule === true, 'в состоянии сцены нет причины-правила RECENT_CALL');
      must(st.pinned.transfer.risk.level === 'high', `уровень риска ${st.pinned.transfer.risk.level}`);
      note(`риск ${st.pinned.transfer.risk.score}; «${texts[0]}»`);
      await page.locator(tid('reason')).first().scrollIntoViewIfNeeded();
      await shot('after');
    },
  },
  // B3. Баннер «Банк вам сейчас не звонит»: приложение открыто во время звонка; ответ колл-центра задаёт пульт
  call_banner: {
    title: 'B3 Баннер «Банк вам сейчас не звонит»', flags: ['call_banner'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      must(!(await page.$(tid('bank-not-calling'))), 'баннер показан без звонка');
      await shot('before');
      await op('POST', `/api/stage/${code}/call`, { on_call: true });
      await page.waitForSelector(tid('bank-not-calling'), { timeout: 30000 });
      note(await page.$eval(tid('bank-not-calling'), (el) => el.textContent.trim().slice(0, 60)));
      await shot('after');
      await op('POST', `/api/stage/${code}/callcenter`, { bank_calling: true });
      await page.waitForSelector(tid('bank-calling'), { timeout: 30000 });
      await shot('bank-calling');
      await op('POST', `/api/stage/${code}/call`, { on_call: false });
      await page.waitForSelector(tid('bank-calling'), { state: 'detached', timeout: 30000 });
      await op('POST', `/api/stage/${code}/callcenter`, { bank_calling: false });
    },
  },
};

// ---------------------------------------------------------------- прогон
(async () => {
  if (!KEY) { console.error('Нужен STAGE_KEY'); process.exit(2); }
  fs.mkdirSync(OUT, { recursive: true });
  const wanted = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(FEATURES);
  const names = (process.env.FEATURE_DEVICES || 'iPhone SE,iPhone 15,Pixel 7').split(',').map((s) => s.trim()).filter(Boolean);
  if (process.env.FEATURE_CDP) names.push('Android Chrome');
  const results = [];
  const { code } = await op('GET', '/api/stage/current');

  for (const key of wanted) {
    const f = FEATURES[key];
    if (!f) { console.error(`Нет функции ${key}`); process.exit(2); }
    console.log(`\n${f.title}`);
    for (const name of names) {
      const slug = `${key}-${name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
      const r = { feature: key, title: f.title, device: name, ok: false, notes: [], shots: [] };
      results.push(r);
      let browser;
      try {
        await op('POST', `/api/stage/${code}/reset`);
        await op('POST', '/api/stage/flags', { all: true, enabled: false });
        for (const flag of f.flags) await op('POST', '/api/stage/flags', { key: flag, enabled: true });
        let ctx, page;
        if (name === 'Android Chrome') {
          browser = await chromium.connectOverCDP(process.env.FEATURE_CDP);
          ctx = browser.contexts()[0];
          page = ctx.pages()[0] || await ctx.newPage();
          await page.evaluate(() => { try { localStorage.clear(); } catch { /* другая страница */ } }).catch(() => undefined);
          r.engine = `настоящий Chrome ${browser.version()} на эмуляторе Android`;
        } else {
          const d = ALL[name];
          browser = await d.engine.launch();
          ctx = await browser.newContext({ ...d.profile, locale: 'ru-RU' });
          page = await ctx.newPage();
          r.engine = `${d.engine.name()} ${browser.version()}`;
        }
        page.on('pageerror', (e) => r.notes.push(`ошибка страницы: ${String(e.message).slice(0, 140)}`));
        const shot = async (n) => {
          const file = `${slug}-${n}.png`;
          await sleep(700);   // дать закончиться анимации появления
          await page.screenshot({ path: path.join(OUT, file) }).catch(() => undefined);
          r.shots.push(file);
        };
        await f.run({ page, ctx, browser, code, shot, note: (t) => r.notes.push(t), device: name });
        r.ok = !r.notes.some((n) => n.startsWith('ошибка страницы'));
        console.log(`  ${r.ok ? '✓ работает' : '✗ дефект'} · ${name} · ${r.notes.join('; ')}`);
      } catch (e) {
        r.error = String(e.message || e).slice(0, 300);
        console.log(`  ✗ дефект · ${name} · ${r.error}`);
      } finally {
        if (browser) await browser.close().catch(() => undefined);
      }
    }
    await op('POST', '/api/stage/flags', { all: true, enabled: false }).catch(() => undefined);
    await op('POST', `/api/stage/${code}/reset`).catch(() => undefined);
  }
  fs.writeFileSync(path.join(OUT, `results-${wanted.join('-').slice(0, 60)}.json`), JSON.stringify(results, null, 2));
  const bad = results.filter((r) => !r.ok).length;
  console.log(`\nИтог: ${results.length - bad} из ${results.length} — работает`);
  process.exit(bad ? 1 : 0);
})();
