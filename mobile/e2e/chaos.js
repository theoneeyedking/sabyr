/**
 * D9. Проверки на отказ: посреди сценария по очереди «умирают» реестр Fabric, языковая модель и сервер WebSocket.
 * Стенд должен показать понятный запасной путь, а не ошибку.
 *
 *   scripts/chaos.sh            — все три проверки (make stage-chaos); сам роняет и поднимает части стенда
 *
 * Этот файл ведёт телефон (Chromium, профиль Pixel 7) и экран сцены. Ронять контейнеры он не умеет: в нужный
 * момент пишет файл-сигнал `kill` в каталог CHAOS_SIG и ждёт `killed`; потом `restore` → `restored`.
 * Переменные: STAGE_URL, STAGE_KEY, CHAOS = ledger | llm | ws, CHAOS_SIG — общий каталог с chaos.sh.
 */
const fs = require('fs');
const path = require('path');
const { chromium, devices } = require('playwright');

const BASE = (process.env.STAGE_URL || 'http://localhost:18080').replace(/\/+$/, '');
const KEY = process.env.STAGE_KEY || '';
const MODE = process.env.CHAOS || 'ws';
const SIG = process.env.CHAOS_SIG || '/sig';
const SHOTS = process.env.CHAOS_SHOTS || path.join(__dirname, 'chaos-shots');
const tid = (id) => `[data-testid="${id}"]`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const TITLES = { ledger: 'Реестр Fabric остановлен', llm: 'Языковая модель не отвечает', ws: 'Сервер WebSocket остановлен' };

async function op(method, p, body) {
  const r = await fetch(BASE + p, {
    method, headers: { 'X-Stage-Key': KEY, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(40000),
  });
  const d = await r.json().catch(() => null);
  if (!r.ok) { const e = new Error(`${method} ${p}: ${r.status} ${d?.error?.code || ''}`); e.status = r.status; throw e; }
  return d;
}

/** Попросить chaos.sh уронить или поднять часть стенда и дождаться, пока он это сделает. */
async function signal(name, done, timeout = 240000) {
  fs.writeFileSync(path.join(SIG, name), String(Date.now()));
  const t0 = Date.now();
  while (!fs.existsSync(path.join(SIG, done))) {
    if (Date.now() - t0 > timeout) throw new Error(`chaos.sh не ответил на сигнал ${name}`);
    await sleep(300);
  }
}

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const notes = [];
  const errors = [];
  const ok = (text, extra = '') => { notes.push(text); console.log(`  ✓ ${text}${extra ? ` (${extra})` : ''}`); };
  const must = (cond, text) => { if (!cond) throw new Error(text); };
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ ...devices['Pixel 7'] });
  const page = await ctx.newPage();
  const screen = await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage();
  const shot = (n, p = page) => p.screenshot({ path: path.join(SHOTS, `${MODE}-${n}.png`) }).catch(() => undefined);
  page.on('pageerror', (e) => errors.push(`ошибка страницы телефона: ${String(e.message).slice(0, 140)}`));
  screen.on('pageerror', (e) => errors.push(`ошибка экрана сцены: ${String(e.message).slice(0, 140)}`));
  /** На телефоне не должно быть сырой ошибки: ни «Ошибка», ни кода ответа сервера, ни текста исключения. */
  const noRawError = async (where) => {
    const text = await page.evaluate(() => document.body.innerText);
    const bad = text.match(/(Internal Server Error|Traceback|\bundefined\b|\bNaN\b|HTTP 5\d\d|http_5\d\d|Failed to fetch|NetworkError|Load failed|Ошибка сервера)/);
    must(!bad, `${where}: на телефоне сырая ошибка «${bad && bad[0]}»`);
  };
  let failed = null;
  let killed = false;
  console.log(`\n${TITLES[MODE]}`);
  try {
    const { code } = await op('GET', '/api/stage/current');
    await op('POST', `/api/stage/${code}/reset`);
    await screen.goto(`${BASE}/stage/#key=${encodeURIComponent(KEY)}`);
    await page.goto(`${BASE}/demo/${code}`, { timeout: 90000 });
    await page.waitForSelector(tid('screen-home'), { timeout: 90000 });
    await op('POST', `/api/stage/${code}/call`, { on_call: true });
    await page.click(tid('tile-transfer'));
    await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
    await page.fill(tid('input-amount'), '1500000');

    if (MODE !== 'ws') { await signal('kill', 'killed'); killed = true; }   // реестр и модель «умирают» до проверки перевода

    let t0 = Date.now();
    await page.click(tid('transfer-continue'));
    await page.waitForSelector(tid('reasons'), { timeout: 45000 });
    const checkMs = Date.now() - t0;
    const reasons = await page.$$eval(tid('reason'), (els) => els.length);
    must(reasons === 3, `причин на экране паузы: ${reasons}`);
    ok('экран паузы с тремя причинами показан', `${checkMs} мс от нажатия`);
    await page.waitForSelector(tid('trusted-pending'), { timeout: 30000 });
    await noRawError('экран паузы');
    let state = (await op('GET', `/api/stage/${code}`)).pinned;

    if (MODE === 'llm') {
      const sources = state.transfer.risk.reasons.map((r) => r.source);
      must(sources.every((s) => s === 'template'), `причины не шаблонные: ${sources}`);
      must(checkMs < 20000, `экран паузы ждал модель ${checkMs} мс`);
      ok('причины — шаблонные, приложение не зависло в ожидании модели', `источники: ${sources.join(', ')}`);
      // помощник: первая реплика приходит заготовленным текстом, с честной подписью
      await page.waitForSelector(`${tid('chat-degraded')}, ${tid('chat-unavailable')}`, { timeout: 30000 });
      must(!(await page.$(tid('chat-unavailable'))), 'помощник показал «недоступен» вместо заготовленного текста');
      const said = (await op('GET', `/api/stage/${code}`)).pinned.transfer.assistant_messages || [];
      must(said.length >= 1 && said[0].text.length > 20, 'заготовленной реплики помощника нет');
      ok('помощник отвечает заготовленным текстом и говорит об этом', `«${said[0].text.slice(0, 60)}…»`);
    }
    if (MODE === 'ledger') {
      const rec = state.ledger.records;
      must(rec.length >= 1 && rec.every((r) => r.status !== 'done'), `записи реестра: ${JSON.stringify(rec.map((r) => r.status))}`);
      ok('запись о предупреждении ждёт в очереди — перевод остановлен и без реестра', `в очереди: ${rec.length}`);
    }
    if (MODE === 'ws') {
      await signal('kill', 'killed'); killed = true;                        // WebSocket «умирает» на экране паузы
      await sleep(1500);
    }
    await shot('pause');

    t0 = Date.now();
    await op('POST', `/api/stage/${code}/trusted`, { decision: 'decline' });
    await page.waitForSelector(tid('final-declined'), { timeout: 30000 });
    const declineMs = Date.now() - t0;
    ok('отказ доверенного лица дошёл до телефона', `${declineMs} мс${MODE === 'ws' ? ', опросом — без WebSocket' : ''}`);
    await noRawError('экран отказа');
    // экран сцены на проекторе тоже должен показать отказ (при мёртвом WebSocket — опросом)
    await screen.waitForFunction(() => /Отклонило/.test(document.getElementById('trusted')?.textContent || ''), null, { timeout: 30000 });
    ok('экран сцены показал отказ', await screen.evaluate(() => document.getElementById('liveText').textContent));
    await shot('declined');
    await shot('screen', screen);

    if (MODE === 'ledger') {
      state = (await op('GET', `/api/stage/${code}`)).pinned;
      must(!state.ledger.flags?.some((f) => f.status === 'done'), 'отметка счёта «записана» при остановленном реестре');
      const text = await screen.evaluate(() => document.getElementById('records').innerText);
      must(/пишем/.test(text), `экран сцены не показывает «пишем…»: ${text.slice(0, 80)}`);
      ok('экран сцены честно показывает «пишем…», а не «записано»');
    }

    await signal('restore', 'restored'); killed = false;

    if (MODE === 'ledger') {
      // реестр вернулся: очередь должна разобраться сама, отметка — попасть в блок, второй акт — сработать
      t0 = Date.now();
      let act = null;
      for (;;) {
        try { act = (await op('POST', `/api/stage/${code}/second-act`)).pinned.second_act; break; } catch (e) {
          if (Date.now() - t0 > 150000) throw new Error(`после возвращения реестра второй акт не сработал: ${e.message}`);
          await sleep(2000);
        }
      }
      must(act.from_ledger && act.risk.score >= 85, `второй акт без отметки из реестра (${act.risk.score})`);
      ok('реестр вернулся: очередь разобралась сама, второй акт увидел отметку', `${Math.round((Date.now() - t0) / 1000)} с после запуска`);
    }
    if (MODE === 'ws') {
      await screen.waitForFunction(() => document.getElementById('liveText').textContent === 'в эфире', null, { timeout: 60000 });
      ok('WebSocket вернулся: экран сцены снова «в эфире» без перезагрузки');
    }
    if (MODE === 'llm') {
      const h = await op('GET', '/api/stage/health');
      ok('модель возвращена', (h.checks.find((c) => c.id === 'llm') || {}).detail || '');
    }
    await op('POST', `/api/stage/${code}/reset`);
  } catch (e) {
    failed = e;
    await shot('failed');
    await shot('failed-screen', screen);
  } finally {
    if (killed) await signal('restore', 'restored').catch(() => undefined);   // стенд не оставляем сломанным
    await browser.close();
  }
  if (errors.length) console.log(`  ! ${errors.join('; ')}`);
  if (failed) { console.log(`  ✗ ${failed.message}`); process.exit(1); }
  console.log('  Итог: запасной путь сработал, ошибок на экранах нет');
})();
