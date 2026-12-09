/* eslint-disable no-console */
// Полевые проверки живого демо — то, что обычно ломается на настоящих телефонах и в мобильной сети.
// Сценарий идёт через ПУБЛИЧНЫЙ адрес (туннель), как у зрителя в зале.
//
//   STAGE_URL=https://….trycloudflare.com STAGE_KEY=… node e2e/stage_field.js
//
// Что проверяется на каждом устройстве:
//   * сценарий целиком: вход по QR → звонок → перевод → пауза → отказ доверенного лица → «Акт 2» → сброс;
//   * WebSocket: соединение открыто, события приходят по нему (а не только опросом);
//   * вёрстка: нет горизонтальной прокрутки, кнопки паузы видны без прокрутки, страница не выше экрана (100vh);
//   * клавиатура: экран сжимается на 40% (как при открытой клавиатуре) — поле суммы и «Продолжить» доступны;
//   * демо /pitch/play/: после нажатия «Смотреть» голос действительно играет (автоплей звука в Safari).
//
// Переменные:
//   FIELD_DEVICES  — список через запятую (по умолчанию «iPhone SE,iPhone 15,Pixel 7»);
//   FIELD_CDP      — адрес отладки настоящего Chrome (Android-эмулятор: adb forward tcp:9222
//                    localabstract:chrome_devtools_remote) — сценарий идёт в нём вместо эмуляции;
//   FIELD_NET=1    — плохая сеть: задержка 150 мс и потери 2% в обе стороны (tc netem + iptables, нужен контейнер
//                    с NET_ADMIN), в Chromium ещё и скорость «медленного 4G»;
//   FIELD_BLACKOUT — обрыв связи на N секунд посреди паузы; отказ доверенного лица приходит во время обрыва,
//                    телефон должен показать его после восстановления. Обрыв — на уровне сети (iptables),
//                    если есть FIELD_NET, иначе — режим «офлайн» браузера. Отказ во время сетевого обрыва шлёт
//                    внешний наблюдатель: скрипт создаёт файл FIELD_SIGNAL и ждёт. FIELD_BLACKOUT_MODE=server —
//                    вместо сети падает сервер WebSocket (наблюдатель перезапускает контейнер ws);
//   FIELD_CROWD=15 — вместо обхода устройств: N телефонов одновременно, каждый в своей сессии;
//   FIELD_SHOTS    — каталог скриншотов и results.json.
const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');
const { chromium, webkit, devices } = require('playwright');

const BASE = (process.env.STAGE_URL || 'http://localhost:18080').replace(/\/+$/, '');
const KEY = process.env.STAGE_KEY || '';
const SHOTS = process.env.FIELD_SHOTS || path.join(__dirname, 'field-shots');
const NET = !!process.env.FIELD_NET;
const BLACKOUT = Number(process.env.FIELD_BLACKOUT || 0);
const CROWD = Number(process.env.FIELD_CROWD || 0);
const SIGNAL = process.env.FIELD_SIGNAL || '';
const AMOUNT = '1500000';
const SLOW_4G = { downloadThroughput: (1.6 * 1024 * 1024) / 8, uploadThroughput: (750 * 1024) / 8, latency: 0 };

const ALL = {
  'iPhone SE': { engine: webkit, profile: devices['iPhone SE'] },
  'iPhone 15': { engine: webkit, profile: devices['iPhone 15'] },
  'Pixel 7': { engine: chromium, profile: devices['Pixel 7'] },
};
const tid = (id) => `[data-testid="${id}"]`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sh = (cmd) => execSync(cmd, { stdio: 'pipe' }).toString();

async function op(method, p, body, tries = 4) {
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
      if (e.status || i >= tries) throw e;      // ответ сервера — не повторяем; обрыв связи — повторяем
      await sleep(1500);
    }
  }
}

async function secondAct(code) {
  const t0 = Date.now();
  for (;;) {
    try {
      const d = await op('POST', `/api/stage/${code}/second-act`);
      return { act: d.pinned.second_act, ms: Date.now() - t0 };
    } catch (e) {
      if (e.status !== 409 || Date.now() - t0 > 60000) throw e;
      await sleep(500);
    }
  }
}

/** Плохая сеть на уровне ядра: задержка и потери настоящих пакетов, а не эмуляция в браузере. */
function shapeNetwork(on) {
  const dev = sh("ip route show default | awk '{print $5; exit}'").trim();
  sh(`tc qdisc del dev ${dev} root 2>/dev/null || true`);
  sh('iptables -F INPUT; iptables -F OUTPUT');
  if (!on) return;
  sh(`tc qdisc add dev ${dev} root netem delay 150ms 20ms loss 2%`);                       // исходящие
  sh('iptables -A INPUT -m statistic --mode random --probability 0.02 -j DROP');           // входящие
}
function blackout(on) {
  if (on) sh('iptables -I INPUT 1 -j DROP; iptables -I OUTPUT 1 -j DROP');
  else sh('iptables -D INPUT -j DROP; iptables -D OUTPUT -j DROP');
}

async function layout(page) {
  return page.evaluate(() => {
    const w = window.innerWidth, h = window.innerHeight;
    const root = document.getElementById('root').getBoundingClientRect();
    const box = (id) => { const el = document.querySelector(`[data-testid="${id}"]`); return el ? el.getBoundingClientRect() : null; };
    const inView = (r) => !!r && r.top >= 0 && r.bottom <= h + 1 && r.left >= 0 && r.right <= w + 1;
    return {
      w, h, vv: window.visualViewport ? Math.round(window.visualViewport.height) : null,
      pageScrollX: document.documentElement.scrollWidth > w + 1,
      rootTallerThanScreen: root.height > h + 1,
      cancelVisible: inView(box('sabyr-cancel')), confirmVisible: inView(box('sabyr-confirm')),
      amountVisible: inView(box('input-amount')), continueVisible: inView(box('transfer-continue')),
    };
  });
}

/** Сценарий на одной странице. Возвращает замеры; ошибки — в r.errors. */
async function scenario(page, ctx, r, { name, slug, pinned = true, code, isChromium }) {
  const step = (text, extra = '') => { r.steps.push(text + (extra ? ` (${extra})` : '')); if (!CROWD) console.log(`  ✓ ${text} ${extra}`); };
  const warn = (text) => { r.warnings.push(text); if (!CROWD) console.log(`  ! ${text}`); };
  const shot = (n) => page.screenshot({ path: path.join(SHOTS, `${slug}-${n}.png`) }).catch(() => undefined);
  const ws = { opened: 0, closed: 0, frames: 0 };
  r.ws = ws;
  page.on('websocket', (s) => {
    if (!s.url().includes('/ws/')) return;
    ws.opened += 1;
    s.on('framereceived', () => { ws.frames += 1; });
    s.on('close', () => { ws.closed += 1; });
  });
  page.on('pageerror', (e) => r.errors.push(`ошибка страницы: ${String(e.message).slice(0, 140)}`));

  let t0 = Date.now();
  await page.goto(`${BASE}/demo/${code}`, { timeout: 90000 });
  await page.waitForSelector(tid('screen-home'), { timeout: 90000 });
  r.loadMs = Date.now() - t0;
  step('вход по ссылке из QR', `${r.loadMs} мс`);
  const balance = (await page.textContent(tid('balance'))).replace(/\s/g, '');
  if (!/2300000/.test(balance)) throw new Error(`баланс: ${balance}`);

  if (pinned) await op('POST', `/api/stage/${code}/call`, { on_call: true });
  await page.click(tid('tile-transfer'));
  await page.waitForSelector(tid('input-account'), { timeout: 30000 });
  if (pinned) {
    await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
    step('«идёт звонок» с пульта виден на телефоне');
  }

  // Клавиатура: в браузерных движках её нет, поэтому сжимаем экран на 40% — как делает Safari и Chrome
  if (!r.cdp) {
    const size = page.viewportSize();
    await page.focus(tid('input-amount'));
    await page.setViewportSize({ width: size.width, height: Math.round(size.height * 0.6) });
    await sleep(400);
    const k = await layout(page);
    await shot('keyboard');
    await page.setViewportSize(size);
    if (!k.amountVisible) r.errors.push('клавиатура: поле суммы уходит за экран');
    else if (!k.continueVisible) warn('клавиатура: кнопка «Продолжить» под клавиатурой — нужно скрыть клавиатуру или прокрутить');
    else step('клавиатура: поле суммы и «Продолжить» видны при экране, сжатом на 40%');
  }
  await page.fill(tid('input-amount'), AMOUNT);
  t0 = Date.now();
  await page.click(tid('transfer-continue'));
  await page.waitForSelector(tid('reasons'), { timeout: 60000 });
  r.checkMs = Date.now() - t0;
  const reasons = await page.$$eval(tid('reason'), (els) => els.length);
  step('пауза Sabyr', `причин: ${reasons}, ${r.checkMs} мс от нажатия`);
  await page.waitForSelector(tid('trusted-pending'), { timeout: 30000 });
  await sleep(900);
  const l = await layout(page);
  r.layout = l;
  if (l.pageScrollX) r.errors.push('вёрстка: горизонтальная прокрутка на экране паузы');
  if (l.rootTallerThanScreen) r.errors.push(`вёрстка: страница выше экрана (${l.h})`);
  if (!l.cancelVisible) r.errors.push('вёрстка: кнопка «Отменить перевод» не видна без прокрутки');
  if (!l.pageScrollX && !l.rootTallerThanScreen && l.cancelVisible) step('вёрстка: без горизонтальной прокрутки, страница по высоте экрана, кнопки видны', `${l.w}×${l.h}`);
  await shot('pause');
  if (!pinned) {
    // зритель: отменяет сам (пульт управляет только сессией «на экране»)
    await page.click(tid('sabyr-cancel'));
    await page.waitForSelector(tid('final-cancelled'), { timeout: 30000 }).catch(async () => {
      // подтверждение отмены, если оно есть
      const yes = await page.$(tid('cancel-confirm')); if (yes) await yes.click();
      await page.waitForSelector('[data-testid^="final-"]', { timeout: 30000 });
    });
    step('зритель отменил перевод сам');
    return;
  }
  if (ws.opened === 0) warn('WebSocket не открылся — события идут опросом');
  else step('WebSocket открыт', `кадров получено: ${ws.frames}`);

  if (BLACKOUT) {
    const before = { ...ws };
    if (NET && SIGNAL) {
      fs.writeFileSync(SIGNAL, String(Date.now()));          // внешний наблюдатель шлёт отказ через 4 с
      // FIELD_BLACKOUT_MODE=server — сеть не трогаем: наблюдатель сам перезапускает сервер WebSocket
      const net = process.env.FIELD_BLACKOUT_MODE !== 'server';
      if (net) blackout(true);
      await sleep(BLACKOUT * 1000);
      if (net) blackout(false);
    } else {
      await ctx.setOffline(true);
      await sleep(4000);
      await op('POST', `/api/stage/${code}/trusted`, { decision: 'decline' });
      await sleep(BLACKOUT * 1000 - 4000);
      await ctx.setOffline(false);
    }
    t0 = Date.now();
    await page.waitForSelector(tid('final-declined'), { timeout: 60000 });
    r.recoverMs = Date.now() - t0;
    await sleep(3000);
    step(`обрыв связи на ${BLACKOUT} с: отказ, пришедший во время обрыва, показан после восстановления`,
      `${r.recoverMs} мс; WebSocket: закрытий ${ws.closed - before.closed}, новых соединений ${ws.opened - before.opened}`);
  } else {
    const framesBefore = ws.frames;
    t0 = Date.now();
    await op('POST', `/api/stage/${code}/trusted`, { decision: 'decline' });
    await page.waitForSelector(tid('final-declined'), { timeout: 60000 });
    r.declineMs = Date.now() - t0;
    step('отказ доверенного лица дошёл до телефона', `${r.declineMs} мс${ws.frames > framesBefore ? ', по WebSocket' : ', опросом'}`);
  }
  await shot('declined');
  const { act, ms } = await secondAct(code);
  r.secondActMs = ms;
  if (!act || !act.from_ledger || act.risk.score < 85) throw new Error(`второй акт: отметка из реестра не сработала (${act && act.risk.score})`);
  step('второй акт: Банк Б увидел отметку из реестра', `риск ${act.risk.score}, ${ms} мс от отказа`);
  await op('POST', `/api/stage/${code}/reset`);
  await page.waitForSelector(tid('stage-message'), { timeout: 30000 });
  step('сброс: телефон показал «Демо завершено»');
}

/** Демо /pitch/play/: голос должен зазвучать после первого нажатия (правило автоплея в Safari). */
async function pitchAudio(page, r) {
  await page.goto(`${BASE}/pitch/play/`, { timeout: 90000 });
  await page.waitForSelector('#start', { timeout: 60000 });
  const before = await page.evaluate(() => [...document.querySelectorAll('audio')].length);
  await page.click('#start');
  await sleep(6000);
  const a = await page.evaluate(() => {
    const out = { speaking: !!(window.speechSynthesis && window.speechSynthesis.speaking), playing: false, t: 0, src: '', err: null };
    // движок держит один Audio() вне DOM — ищем его в глобальном состоянии, иначе судим по субтитрам
    const cap = document.querySelector('#cap');
    out.caption = cap ? cap.textContent.trim().slice(0, 60) : '';
    return out;
  });
  r.pitch = { audioTagsBefore: before, ...a };
  return a;
}

async function runDevice(name, results) {
  const slug = (process.env.FIELD_TAG ? `${process.env.FIELD_TAG}-` : '') + name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const r = { device: name, net: NET ? '150 мс, потери 2%' : 'без ограничений', steps: [], warnings: [], errors: [] };
  results.push(r);
  console.log(`\n${name}${NET ? ' · плохая сеть' : ''}${BLACKOUT ? ` · обрыв ${BLACKOUT} с` : ''}`);
  let browser, ctx, page;
  const cdp = name === 'Android Chrome';
  try {
    const st = await op('POST', `/api/stage/${(await op('GET', '/api/stage/current')).code}/reset`);
    if (cdp) {
      r.cdp = true;
      browser = await chromium.connectOverCDP(process.env.FIELD_CDP);
      ctx = browser.contexts()[0];
      page = ctx.pages()[0] || await ctx.newPage();
      r.engine = `настоящий Chrome ${browser.version()} на эмуляторе Android`;
    } else {
      const d = ALL[name];
      browser = await d.engine.launch();
      ctx = await browser.newContext({ ...d.profile, locale: 'ru-RU' });
      page = await ctx.newPage();
      r.engine = `${d.engine.name()} ${browser.version()}`;
      if (NET && d.engine === chromium) {
        const c = await ctx.newCDPSession(page);
        await c.send('Network.enable');
        await c.send('Network.emulateNetworkConditions', { offline: false, ...SLOW_4G });
      }
    }
    await scenario(page, ctx, r, { name, slug, code: st.code });
    if (!cdp && !NET && !BLACKOUT) {
      // звук демо: слушаем сам элемент Audio через перехват play()
      const p2 = await ctx.newPage();
      await p2.addInitScript(() => {
        window.__audio = { calls: 0, ok: 0, rejected: [], playingAt: 0 };
        const orig = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function play(...args) {
          window.__audio.calls += 1;
          const el = this;
          const p = orig.apply(this, args);
          if (p && p.then) p.then(() => { window.__audio.ok += 1; window.__audio.el = el; }, (e) => window.__audio.rejected.push(`${e.name}`));
          return p;
        };
      });
      await pitchAudio(p2, r);
      const a = await p2.evaluate(() => ({ calls: window.__audio.calls, ok: window.__audio.ok, rejected: window.__audio.rejected.slice(0, 3),
        time: window.__audio.el ? window.__audio.el.currentTime : 0, tag: window.__audio.el ? window.__audio.el.tagName : '' }));
      r.pitch = { ...r.pitch, ...a };
      if (a.ok > 0 && a.rejected.filter((x) => x === 'NotAllowedError').length === 0) {
        r.steps.push(`демо /pitch/play/: после нажатия «Смотреть» звук запущен (play() принят ${a.ok} раз, отказов автоплея нет)`);
        console.log(`  ✓ демо /pitch/play/: звук запущен после нажатия ${JSON.stringify(a)}`);
      } else if (a.rejected.includes('NotAllowedError')) {
        r.errors.push(`демо: браузер запретил звук (NotAllowedError) ${JSON.stringify(a)}`);
      } else {
        r.warnings.push(`демо: звук не подтверждён в этом движке ${JSON.stringify(a)} — сборка WebKit для Linux может не уметь MP3`);
        console.log(`  ! демо: звук не подтверждён ${JSON.stringify(a)}`);
      }
      await p2.screenshot({ path: path.join(SHOTS, `${slug}-pitch.png`) }).catch(() => undefined);
      await p2.close();
    }
  } catch (e) {
    r.errors.push(String(e.message).split('\n')[0]);
    if (page) await page.screenshot({ path: path.join(SHOTS, `${slug}-error.png`) }).catch(() => undefined);
  } finally {
    if (NET) { try { blackout(false); } catch { /* не было обрыва */ } }
    if (browser) await (cdp ? Promise.resolve() : browser.close()).catch(() => undefined);
  }
  for (const e of r.errors) console.log(`  ✗ ${e}`);
}

/** N телефонов одновременно, каждый в своей сессии; первый — «на экране» (с LLM и вторым актом). */
async function crowd(results) {
  const st = await op('POST', `/api/stage/${(await op('GET', '/api/stage/current')).code}/reset`);
  const browser = await chromium.launch();
  console.log(`\n${CROWD} телефонов одновременно через ${BASE}`);
  const t0 = Date.now();
  // доброволец входит первым — его сессия «на экране»
  const jobs = [];
  for (let i = 0; i < CROWD; i++) {
    const r = { device: `телефон ${i + 1}${i === 0 ? ' (на экране)' : ''}`, steps: [], warnings: [], errors: [] };
    results.push(r);
    const profile = i % 3 === 0 ? devices['Pixel 7'] : i % 3 === 1 ? devices['Galaxy S9+'] : devices['Pixel 5'];
    const job = (async () => {
      const ctx = await browser.newContext({ ...profile, locale: 'ru-RU' });
      const page = await ctx.newPage();
      try {
        if (i > 0) await sleep(1500 + Math.random() * 1500);      // зрители сканируют QR следом за добровольцем
        await scenario(page, ctx, r, { name: r.device, slug: `crowd-${i + 1}`, pinned: i === 0, code: st.code, isChromium: true });
      } catch (e) {
        r.errors.push(String(e.message).split('\n')[0]);
        await page.screenshot({ path: path.join(SHOTS, `crowd-${i + 1}-error.png`) }).catch(() => undefined);
      } finally { await ctx.close().catch(() => undefined); }
    })();
    jobs.push(job);
  }
  await Promise.all(jobs);
  await browser.close();
  const ok = results.filter((r) => !r.errors.length);
  const nums = (k) => results.map((r) => r[k]).filter((v) => typeof v === 'number').sort((a, b) => a - b);
  const med = (a) => (a.length ? a[Math.floor(a.length / 2)] : null);
  const load = nums('loadMs'), check = nums('checkMs');
  console.log(`  без ошибок: ${ok.length} из ${CROWD}, всего ${Math.round((Date.now() - t0) / 1000)} с`);
  console.log(`  вход по QR: медиана ${med(load)} мс, максимум ${load[load.length - 1]} мс`);
  console.log(`  проверка перевода (до экрана паузы): медиана ${med(check)} мс, максимум ${check[check.length - 1]} мс`);
  const v = results[0];
  console.log(`  доброволец: ${v.errors.length ? `ОШИБКА ${v.errors[0]}` : `отказ за ${v.declineMs} мс, второй акт через ${v.secondActMs} мс`}`);
  for (const r of results) for (const e of r.errors) console.log(`  ✗ ${r.device}: ${e}`);
  const health = await op('GET', '/api/stage/health');
  for (const c of health.checks) console.log(`  ${c.status === 'ok' ? '✓' : c.status === 'warn' ? '!' : '✗'} ${c.title}: ${c.detail}`);
}

(async () => {
  if (!KEY) { console.error('Нужен STAGE_KEY'); process.exit(2); }
  fs.mkdirSync(SHOTS, { recursive: true });
  const results = [];
  if (NET) shapeNetwork(true);
  try {
    if (CROWD) await crowd(results);
    else {
      const names = (process.env.FIELD_DEVICES || (process.env.FIELD_CDP ? 'Android Chrome' : 'iPhone SE,iPhone 15,Pixel 7')).split(',').map((s) => s.trim());
      for (const n of names) await runDevice(n, results);
    }
  } finally {
    if (NET) { try { shapeNetwork(false); } catch { /* контейнер без NET_ADMIN */ } }
  }
  const tag = process.env.FIELD_TAG || (CROWD ? 'crowd' : 'devices');
  fs.writeFileSync(path.join(SHOTS, `results-${tag}.json`), JSON.stringify(results, null, 2));
  const failed = results.filter((r) => r.errors.length).length;
  console.log(`\nИтог: ${results.length - failed} из ${results.length} без ошибок`);
  process.exit(failed ? 1 : 0);
})();
