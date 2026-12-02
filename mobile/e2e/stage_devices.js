/* eslint-disable no-console */
// Живое демо на эмулированных телефонах: вход по QR-ссылке, «звонок» с пульта, перевод, отказ доверенного лица,
// сброс. Плюс замер первой загрузки на 4G, проверка горизонтальной прокрутки и скриншоты.
//
//   STAGE_URL=http://localhost:18080 STAGE_KEY=… node e2e/stage_devices.js
//
// WebKit (Safari) требует системных библиотек; проще запускать в образе Playwright:
//   docker run --rm --network host -v "$PWD/..":/w -w /w/mobile -e STAGE_URL -e STAGE_KEY \
//     mcr.microsoft.com/playwright:v1.65.1-noble node e2e/stage_devices.js
//
// Переменные: STAGE_URL (адрес сервера), STAGE_KEY (ключ ведущего), STAGE_SHOTS (каталог скриншотов,
// по умолчанию ../docs/screenshots/stage), STAGE_ONLY (имя устройства — прогнать одно).
// Сервер должен работать без ключа LLM или с запасом лимита: один прогон — до 3 запросов на устройство.
// Второй акт требует реестра: отметка должна попасть в блок. На стенде без Fabric — STAGE_NO_LEDGER=1 (шаг пропускается).
const fs = require('fs');
const path = require('path');
const { chromium, webkit, devices } = require('playwright');

const BASE = (process.env.STAGE_URL || 'http://localhost:18080').replace(/\/+$/, '');
const KEY = process.env.STAGE_KEY || '';
const SHOTS = process.env.STAGE_SHOTS || path.join(__dirname, '..', '..', 'docs', 'screenshots', 'stage');
const AMOUNT = '1500000';

// Сети как в Chrome DevTools / Lighthouse: скорость в байтах в секунду, задержка в мс
const NETWORKS = {
  '4G': { downloadThroughput: (9 * 1024 * 1024) / 8, uploadThroughput: (1.5 * 1024 * 1024) / 8, latency: 85 },
  'медленный 4G': { downloadThroughput: (1.6 * 1024 * 1024) / 8, uploadThroughput: (750 * 1024) / 8, latency: 150 },
};

const DEVICES = [
  { name: 'iPhone SE', engine: webkit, profile: devices['iPhone SE'] },
  { name: 'iPhone 15', engine: webkit, profile: devices['iPhone 15'] },
  { name: 'Pixel 7', engine: chromium, profile: devices['Pixel 7'] },
  {
    // маленький Android с крупным текстом: масштаб 125% ≈ ширина 288 CSS-пикселей
    name: 'Android 360, текст 125%', engine: chromium,
    profile: { ...devices['Galaxy S9+'], viewport: { width: 288, height: 592 }, deviceScaleFactor: 3.75 },
  },
];

async function op(method, p, body) {
  const r = await fetch(BASE + p, {
    method, headers: { 'X-Stage-Key': KEY, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json().catch(() => null);
  if (!r.ok) throw new Error(`${method} ${p} → ${r.status} ${JSON.stringify(d)}`);
  return d;
}

/** Второй акт с пульта: ждём, пока отметка счёта попадёт в блок реестра (до 30 с). */
async function secondAct(code) {
  const t0 = Date.now();
  for (;;) {
    const r = await fetch(`${BASE}/api/stage/${code}/second-act`, { method: 'POST', headers: { 'X-Stage-Key': KEY } });
    const d = await r.json().catch(() => null);
    if (r.ok) return { act: d.pinned.second_act, ms: Date.now() - t0 };
    if (r.status !== 409 || Date.now() - t0 > 30000) throw new Error(`второй акт: ${r.status} ${JSON.stringify(d && d.error)}`);
    await new Promise((res) => setTimeout(res, 500));
  }
}

const tid = (id) => `[data-testid="${id}"]`;

/** Элементы, вылезающие за ширину экрана вне контейнеров с собственной прокруткой или обрезкой. */
async function overflow(page) {
  return page.evaluate(() => {
    const w = window.innerWidth;
    const clipped = (el) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const ox = getComputedStyle(p).overflowX;
        if (ox === 'auto' || ox === 'scroll' || ox === 'hidden') return true;
      }
      return false;
    };
    const bad = [];
    for (const el of document.querySelectorAll('#root *')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if ((r.right > w + 1 || r.left < -1) && !clipped(el)) {
        bad.push(`${el.getAttribute('data-testid') || el.tagName.toLowerCase()} ${Math.round(r.left)}..${Math.round(r.right)}`);
      }
    }
    return { pageScroll: document.documentElement.scrollWidth > w + 1, items: bad.slice(0, 5) };
  });
}

async function measureLoad(device, network) {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ ...device.profile });
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  await cdp.send('Network.emulateNetworkConditions', { offline: false, ...NETWORKS[network] });
  const st = await op('GET', '/api/stage/current');
  let bytes = 0;
  page.on('response', async (res) => {
    const len = Number(res.headers()['content-length'] || 0);
    bytes += len;
  });
  const t0 = Date.now();
  await page.goto(`${BASE}/demo/${st.code}`);
  await page.waitForSelector(tid('screen-home'), { timeout: 60000 });
  const ms = Date.now() - t0;
  await browser.close();
  return { ms, kb: Math.round(bytes / 1024) };
}

async function run(device, results) {
  fs.mkdirSync(SHOTS, { recursive: true });
  const slug = device.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const r = { device: device.name, engine: device.engine.name(), steps: [], overflow: [], errors: [] };
  results.push(r);
  const step = (name, extra = '') => { r.steps.push(name + (extra ? ` (${extra})` : '')); console.log(`  ✓ ${name} ${extra}`); };
  const browser = await device.engine.launch();
  const ctx = await browser.newContext({ ...device.profile, locale: 'ru-RU' });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => r.errors.push(String(e.message).slice(0, 160)));
  const shot = (name) => page.screenshot({ path: path.join(SHOTS, `${slug}-${name}.png`) });
  const check = async (where) => {
    await page.waitForTimeout(900);   // анимации появления
    const o = await overflow(page);
    if (o.pageScroll || o.items.length) r.overflow.push(`${where}: ${o.pageScroll ? 'прокрутка страницы; ' : ''}${o.items.join(', ')}`);
  };

  try {
    const st = await op('POST', `/api/stage/${(await op('GET', '/api/stage/current')).code}/reset`);
    let t0 = Date.now();
    await page.goto(`${BASE}/demo/${st.code}`);
    await page.waitForSelector(tid('screen-home'), { timeout: 30000 });
    r.loadLocalMs = Date.now() - t0;
    step('вход по ссылке из QR', `${r.loadLocalMs} мс без ограничения сети`);
    r.fontsOk = await page.evaluate(() => document.fonts.check('16px Onest_400Regular'));
    const balance = await page.textContent(tid('balance'));
    if (!/2\s?300\s?000/.test(balance.replace(/ /g, ' '))) throw new Error(`баланс: ${balance}`);
    if (await page.$(tid('logout'))) throw new Error('у добровольца видна кнопка «Выйти»');
    await check('главный');
    await shot('1-home');

    t0 = Date.now();
    await op('POST', `/api/stage/${st.code}/call`, { on_call: true });
    await page.waitForSelector(tid('tile-transfer'));
    await page.click(tid('tile-transfer'));
    await page.waitForSelector(tid('signals-note'), { timeout: 10000 });
    step('«идёт звонок» с пульта виден на телефоне', `${Date.now() - t0} мс вместе с переходом`);
    const account = await page.inputValue(tid('input-account'));
    const pinned = (await op('GET', `/api/stage/${st.code}`)).pinned;
    if (account.replace(/\s/g, '') !== pinned.scam_account) throw new Error(`получатель не заполнен: «${account}»`);
    step('получатель уже заполнен');
    await page.fill(tid('input-amount'), AMOUNT);
    await check('перевод');
    await shot('2-transfer');

    await page.click(tid('transfer-continue'));
    await page.waitForSelector(tid('reasons'), { timeout: 30000 });
    const reasons = await page.$$eval(tid('reason'), (els) => els.length);
    step('пауза Sabyr', `причин: ${reasons}`);
    await page.waitForSelector(tid('trusted-pending'), { timeout: 15000 });
    await check('пауза');
    await shot('3-sabyr');

    t0 = Date.now();
    await op('POST', `/api/stage/${st.code}/trusted`, { decision: 'decline' });
    await page.waitForSelector(tid('final-declined'), { timeout: 15000 });
    r.declineMs = Date.now() - t0;
    step('отказ доверенного лица с пульта дошёл до телефона', `${r.declineMs} мс`);
    await check('итог');
    await shot('4-declined');

    if (process.env.STAGE_NO_LEDGER) {
      step('второй акт пропущен', 'STAGE_NO_LEDGER: стенд без реестра');
    } else {
      const { act, ms } = await secondAct(st.code);
      r.secondActMs = ms;
      if (!act || !act.from_ledger || act.risk.score < 85) throw new Error(`второй акт: отметка из реестра не сработала ${JSON.stringify(act && act.risk.score)}`);
      step('второй акт: Банк Б увидел отметку из реестра', `риск ${act.risk.score}, отметил ${act.flagged_by.join(', ')}, ${ms} мс от отказа`);
    }

    t0 = Date.now();
    await op('POST', `/api/stage/${st.code}/reset`);
    await page.waitForSelector(tid('stage-message'), { timeout: 15000 });
    step('«Сбросить демо» — телефон показал «Демо завершено»', `${Date.now() - t0} мс`);
    await check('сброс');
    await shot('5-ended');
  } catch (e) {
    r.errors.push(String(e.message).split('\n')[0]);
    await shot('error').catch(() => undefined);
    console.log(`  ✗ ${e.message.split('\n')[0]}`);
  } finally {
    await browser.close();
  }

  if (device.engine === chromium) {
    r.load = {};
    for (const net of Object.keys(NETWORKS)) {
      r.load[net] = await measureLoad(device, net);
      console.log(`  ⏱ первая загрузка на «${net}»: ${r.load[net].ms} мс`);
    }
  }
}

async function stageScreens() {
  // экран сцены и пульт в момент, когда у добровольца пауза
  const st = await op('POST', `/api/stage/${(await op('GET', '/api/stage/current')).code}/reset`);
  const browser = await chromium.launch();
  const phone = await (await browser.newContext({ ...devices['Pixel 7'] })).newPage();
  await phone.goto(`${BASE}/demo/${st.code}`);
  await phone.waitForSelector(tid('screen-home'));
  await op('POST', `/api/stage/${st.code}/call`, { on_call: true });
  await phone.click(tid('tile-transfer'));
  await phone.fill(tid('input-amount'), AMOUNT);
  await phone.click(tid('transfer-continue'));
  await phone.waitForSelector(tid('reasons'));
  for (const [file, url, viewport] of [
    ['screen-live', '/stage/', { width: 1920, height: 1080 }],
    ['control', '/stage/control.html', { width: 1280, height: 1000 }],
  ]) {
    const ctx = await browser.newContext({ viewport });
    const page = await ctx.newPage();
    await page.goto(`${BASE}${url}#key=${encodeURIComponent(KEY)}`);
    await page.waitForTimeout(2500);
    await page.screenshot({ path: path.join(SHOTS, `${file}.png`) });
    await ctx.close();
  }
  if (!process.env.STAGE_NO_LEDGER) {
    // второй акт: экран сцены и пульт после отказа доверенного лица
    await op('POST', `/api/stage/${st.code}/trusted`, { decision: 'decline' });
    await secondAct(st.code);
    for (const [file, url, viewport] of [
      ['screen-act2', '/stage/', { width: 1920, height: 1080 }],
      ['control-act2', '/stage/control.html', { width: 1280, height: 1000 }],
    ]) {
      const ctx = await browser.newContext({ viewport });
      const page = await ctx.newPage();
      await page.goto(`${BASE}${url}#key=${encodeURIComponent(KEY)}`);
      await page.waitForTimeout(2500);
      await page.screenshot({ path: path.join(SHOTS, `${file}.png`) });
      await ctx.close();
    }
  }
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
    const page = await ctx.newPage();
    await page.goto(`${BASE}/stage/health.html#key=${encodeURIComponent(KEY)}`);
    await page.waitForTimeout(3000);
    await page.screenshot({ path: path.join(SHOTS, 'health.png') });
    await ctx.close();
  }
  await op('POST', `/api/stage/${st.code}/reset`);
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  const idle = await ctx.newPage();
  await idle.goto(`${BASE}/stage/#key=${encodeURIComponent(KEY)}`);
  await idle.waitForTimeout(2000);
  await idle.screenshot({ path: path.join(SHOTS, 'screen-qr.png') });
  await browser.close();
}

(async () => {
  if (!KEY) throw new Error('Нужен STAGE_KEY');
  const results = [];
  for (const d of DEVICES.filter((x) => !process.env.STAGE_ONLY || x.name === process.env.STAGE_ONLY)) {
    console.log(`\n${d.name} (${d.engine.name()})`);
    await run(d, results);
  }
  if (!process.env.STAGE_ONLY || process.env.STAGE_SCREENS) await stageScreens();
  fs.writeFileSync(path.join(SHOTS, 'results.json'), JSON.stringify(results, null, 2));
  const failed = results.filter((r) => r.errors.length || r.overflow.length);
  console.log(`\nИтог: ${results.length - failed.length} из ${results.length} устройств без ошибок`);
  for (const f of failed) console.log(` - ${f.device}: ${[...f.errors, ...f.overflow].join(' | ')}`);
  process.exit(failed.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
