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
/** Сценарий до отказа доверенного лица: звонок → перевод 1,5 млн на счёт мошенника → пауза → отказ с пульта. */
async function stoppedTransfer(page, code) {
  await openTransfer(page, code);
  await op('POST', `/api/stage/${code}/call`, { on_call: true });
  await page.click(tid('tile-transfer'));
  await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
  await page.fill(tid('input-amount'), '1500000');
  await page.click(tid('transfer-continue'));
  await page.waitForSelector(tid('trusted-pending'), { timeout: 60000 });
  await op('POST', `/api/stage/${code}/trusted`, { decision: 'decline' });
  await sleep(1500);
}

/** Страница ведущего (кабинет банка, досье) на экране ноутбука; ключ — в #key=…, не в запросе. */
// Страницы ведущего (кабинет банка, досье) открываются на «ноутбуке»: при проверке в настоящем Chrome на Android
// (FEATURE_CDP) это отдельный Chromium — телефонный Chrome второго контекста не даёт.
let laptop = null;
async function deskPage(browser, p) {
  if (browser.sabyrPhone) laptop = laptop || await chromium.launch();
  const ctx = await (browser.sabyrPhone ? laptop : browser).newContext({ viewport: { width: 1366, height: 768 }, locale: 'ru-RU' });
  const desk = await ctx.newPage();
  await desk.goto(`${BASE}${p}#key=${encodeURIComponent(KEY)}`, { timeout: 60000 });
  return desk;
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
  // B2. Досье спора: остановленный перевод → в кабинете банка ссылка «досье спора» → страница для печати
  dispute_dossier: {
    title: 'B2 Досье спора', flags: ['dispute_dossier'],
    async run({ page, browser, code, shot, note }) {
      await stoppedTransfer(page, code);
      const desk = await deskPage(browser, '/stage/bank.html');
      const link = 'a.t-proof[href*="dossier.html"]';
      await desk.waitForSelector(link, { timeout: 30000 });
      await shot('before', desk);                                 // кабинет банка: у перевода появилась ссылка на досье
      const href = await desk.getAttribute(link, 'href');
      must(!/key=/i.test(href), 'ключ ведущего попал в адрес досье');
      await desk.goto(`${BASE}/stage/${href}`, { timeout: 60000 });
      await desk.waitForSelector('#verdict', { timeout: 30000 });
      // записи идут в блок несколько секунд — если вердикт ещё «ждём», перечитываем
      for (let i = 0; i < 6 && !(await desk.$('#verdict.ok')); i++) {
        await sleep(4000);
        await desk.reload();
        await desk.waitForSelector('#verdict', { timeout: 30000 });
      }
      must(await desk.$('#verdict.ok'), `вердикт досье: ${await desk.$eval('#verdict', (el) => el.textContent.trim())}`);
      const text = await desk.$eval('#page', (el) => el.innerText);
      must(/Что показали клиенту/i.test(text) && /Хронология/i.test(text), 'в досье нет разделов');
      must(/Доверенное лицо:/i.test(text), 'в досье нет ответа доверенного лица');
      must(/блок \d+/i.test(text), 'в досье нет номера блока Fabric');
      must((await desk.$$('.d-reasons li')).length === 3, 'в досье не три причины');
      note(`${await desk.$eval('#verdict', (el) => el.textContent.trim())}; ${(text.match(/блок \d+/gi) || []).join(', ')}`);
      await shot('after', desk, true);
      await desk.context().close();
    },
  },
  // B6. «Фейковый магазин»: кнопка на пульте — звонка нет, сумма предоплаты в форме, перевод ловит модель получателя
  fake_shop: {
    title: 'B6 «Фейковый магазин»', flags: ['fake_shop'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      await shot('before');
      const st0 = await op('POST', `/api/stage/${code}/scenario`, { kind: 'fake_shop' });
      must(st0.scenario && st0.scenario.kind === 'fake_shop', 'пульт не включил сценарий');
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('scenario-note'), { timeout: 30000 });
      must(!(await page.$(tid('signals-note'))), 'в сценарии без звонка показан сигнал звонка');
      const amount = (await page.inputValue(tid('input-amount'))).replace(/\D/g, '');
      must(amount === '45000', `сумма предоплаты не подставилась: «${amount}»`);
      await shot('form');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('reasons'), { timeout: 60000 });
      const st = await op('GET', `/api/stage/${code}`);
      const risk = st.pinned.transfer.risk;
      must(risk.level === 'high', `уровень риска ${risk.level}`);
      must(!risk.reasons.some((r) => /CALL/.test(r.code)), 'среди причин есть звонок');
      note(`риск ${risk.score} без звонка; причины: ${risk.reasons.map((r) => r.code).join(', ')}`);
      await page.locator(tid('reason')).first().scrollIntoViewIfNeeded();
      await shot('after');
    },
  },
  // B7. Адаптер Антифрод-центра: в кабинете банка — место под отметку центра, заглушка честно «не подключён»
  antifraud_adapter: {
    title: 'B7 Адаптер Антифрод-центра', flags: ['antifraud_adapter'],
    async run({ page, browser, code, shot, note }) {
      await stoppedTransfer(page, code);
      const desk = await deskPage(browser, '/stage/bank.html');
      await desk.waitForSelector('#af:not(.hidden)', { timeout: 30000 });
      await desk.waitForSelector('.acc-marks .centre', { timeout: 30000 });
      const head = await desk.$eval('#af', (el) => el.textContent.trim());
      const mark = await desk.$eval('.acc-marks .centre', (el) => el.innerText.replace(/\s+/g, ' ').trim());
      must(/не подключён/.test(head) && /нужен доступ банка/.test(mark) && /тестовая заглушка/.test(mark), `подпись заглушки: ${mark}`);
      note(mark);
      await shot('after', desk);
      await desk.context().close();
    },
  },
  // E1. Теневой режим: тот же перевод, что в основном сценарии, проходит без паузы; решение Sabyr — в кабинете банка
  shadow_mode: {
    title: 'E1 Теневой режим', flags: ['shadow_mode'],
    async run({ page, browser, code, shot, note }) {
      await openTransfer(page, code);
      const st0 = await op('POST', `/api/stage/${code}/shadow`, { on: true });
      must(st0.shadow && st0.shadow.on === true, 'пульт не включил теневой режим');
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('input-amount'), { timeout: 30000 });
      await page.fill(tid('input-amount'), '1500000');
      await shot('before');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('screen-confirm'), { timeout: 60000 });       // обычное подтверждение, не пауза
      must(!(await page.$(tid('screen-sabyr'))) && !(await page.$(tid('reasons'))), 'клиент в теневом режиме увидел предупреждение');
      await shot('phone');
      const desk = await deskPage(browser, '/stage/bank.html?tab=shadow');
      await desk.waitForSelector('#pane-shadow:not(.hidden) .sh-row', { timeout: 30000 });
      const would = await desk.$eval('.sh-row .would', (el) => el.textContent.trim());
      must(/поставил бы на паузу/.test(would), `в журнале теневого режима: ${would}`);
      must((await desk.$$('.sh-row .t-reasons li')).length === 3, 'в журнале не три причины');
      note(would);
      await shot('after', desk);
      // «теневой прогон» с пульта добавляет вторую запись без участия телефона
      await op('POST', `/api/stage/${code}/shadow-run`);
      await desk.waitForFunction(() => document.querySelectorAll('.sh-row').length === 2, null, { timeout: 30000 });
      await desk.context().close();
    },
  },
  // E2. «Что вам скажут дальше»: на экране паузы — шкала «шаг 3 из 4» и следующая фраза мошенника
  next_steps: {
    title: 'E2 «Что вам скажут дальше»', flags: ['next_steps'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      await op('POST', `/api/stage/${code}/call`, { on_call: true });
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
      await page.fill(tid('input-amount'), '1500000');
      await shot('before');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('reasons'), { timeout: 60000 });
      await page.waitForSelector(tid('next-steps'), { timeout: 30000 });
      const step = (await page.textContent(tid('next-steps-step'))).trim();
      const phrase = (await page.textContent(tid('next-phrase'))).trim();
      must(/3/.test(step) && /4/.test(step), `шкала шагов: «${step}»`);
      must(phrase.length > 20, 'нет следующей фразы мошенника');
      note(`${step}; ${phrase.slice(0, 70)}…`);
      await page.locator(tid('next-steps')).scrollIntoViewIfNeeded();
      await shot('after');
    },
  },
  // E3. Sabyr для получателя: владелец счёта-дропа видит предупреждение и сообщает в банк; у Гульнары карточки нет
  recipient_guard: {
    title: 'E3 Sabyr для получателя', flags: ['recipient_guard'],
    async run({ page, browser, code, shot, note, device }) {
      await openTransfer(page, code);
      await page.waitForTimeout(1500);
      must(!(await page.$(tid('recipient-guard'))), 'обычный клиент увидел предупреждение для получателя');
      await shot('before');
      // владелец счёта — второй телефон; в настоящем Chrome на Android второго контекста нет: та же вкладка,
      // сессия добровольца к этому шагу уже не нужна
      const octx = ALL[device] ? await browser.newContext({ ...ALL[device].profile, locale: 'ru-RU' }) : null;
      const owner = octx ? await octx.newPage() : page;
      await owner.goto(`${BASE}/demo/${code}/recipient#key=${encodeURIComponent(KEY)}`, { timeout: 90000 });
      await owner.waitForSelector(tid('recipient-guard'), { timeout: 90000 });
      must((await owner.$$(tid('recipient-sign'))).length >= 2, 'меньше двух признаков');
      must(/232-1/.test(await owner.textContent(tid('recipient-law'))), 'нет статьи об ответственности');
      await shot('phone', owner);
      await owner.click(tid('recipient-report'));
      await owner.waitForSelector(tid('recipient-reported'), { timeout: 30000 });
      await shot('after', owner);
      const desk = await deskPage(browser, '/stage/bank.html');
      await desk.waitForSelector('.owner-report', { timeout: 30000 });
      note((await desk.textContent('.owner-report')).replace(/\s+/g, ' ').trim().slice(0, 110));
      await shot('cabinet', desk);
      await desk.context().close();
      if (octx) await octx.close();
    },
  },
  // E4. «Меня обманули»: в истории у состоявшегося перевода — сообщение в банк, отметка счёта и черновик заявления
  report_scam: {
    title: 'E4 «Меня обманули»', flags: ['report_scam'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      // свой перевод: 14 000 ₸ знакомому получателю из недавних проходит без вопросов и исполняется
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('recent-recipient'), { timeout: 30000 });
      await page.locator(tid('recent-recipient')).first().click();
      await page.fill(tid('input-amount'), '14000');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('confirm-submit'), { timeout: 60000 });
      await page.click(tid('confirm-submit'));
      await page.waitForSelector(tid('final-home'), { timeout: 30000 });
      await page.click(tid('final-home'));
      await page.click(tid('tile-history'));
      await page.waitForSelector(tid('scammed-open'), { timeout: 60000 });
      must((await page.$$(tid('scammed-open'))).length === 1, 'кнопка есть у заготовленной истории');
      await shot('before');
      await page.locator(tid('scammed-open')).first().click();
      await page.waitForSelector(tid('scammed-ask'), { timeout: 15000 });
      await page.click(tid('scammed-confirm'));
      await page.waitForSelector(tid('scammed-done'), { timeout: 30000 });
      await page.locator(tid('scammed-done')).scrollIntoViewIfNeeded();
      await shot('after');
      // черновик заявления — настоящий PDF на обоих языках (ссылку берём у сервера: вкладку e2e не открывает)
      const token = await page.evaluate(() => localStorage.getItem('sabyr.token'));
      const list = await (await page.request.get(`${BASE}/api/scam-reports`, { headers: { Authorization: `Token ${token}` } })).json();
      must(list.items.length === 1, 'сообщение не сохранилось');
      for (const lang of ['ru', 'kz']) {
        const pdf = await page.request.get(`${BASE}${list.items[0].statement_url}?lang=${lang}`);
        const body = await pdf.body();
        must(pdf.status() === 200 && body.slice(0, 5).toString() === '%PDF-', `черновик (${lang}) не PDF`);
      }
      must(list.available.length === 0, 'о том же переводе можно сообщить второй раз');
      note('сообщение сохранено, черновик заявления — PDF на русском и казахском');
    },
  },
  // E5. Граф связей: в кабинете банка — счёт получателя, его отправители из истории и живая попытка клиента
  bank_graph: {
    title: 'E5 Граф связей', flags: ['bank_graph'],
    async run({ page, browser, code, shot, note }) {
      await openTransfer(page, code);
      const desk = await deskPage(browser, '/stage/bank.html?tab=graph');
      await desk.waitForSelector('#pane-graph:not(.hidden) #gr-svg circle[data-role="drop"]', { timeout: 30000 });
      const before = await desk.$$eval('#gr-svg path.e', (els) => els.length);
      must(before >= 5, `в графе мало рёбер истории: ${before}`);
      must((await desk.$$('#gr-svg circle[data-role="victim"]')).length === 0, 'клиент в графе до перевода');
      await shot('before', desk);
      await op('POST', `/api/stage/${code}/call`, { on_call: true });
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
      await page.fill(tid('input-amount'), '1500000');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('reasons'), { timeout: 60000 });
      await desk.waitForSelector('#gr-svg circle[data-role="victim"]', { timeout: 30000 });   // граф обновился сам
      await desk.waitForSelector('#gr-svg path.e.pending', { timeout: 30000 });
      await shot('phone');
      await page.waitForSelector(tid('trusted-pending'), { timeout: 60000 });
      await op('POST', `/api/stage/${code}/trusted`, { decision: 'decline' });
      await desk.waitForSelector('#gr-svg path.e.stopped', { timeout: 30000 });
      const stopped = (await desk.textContent('#gr-stopped')).trim();
      must(/1 500 000/.test(stopped.replace(/\u00a0/g, ' ')), `«Остановлено» в графе: ${stopped}`);
      note(`рёбер истории: ${before}; остановлено ${stopped}`);
      await shot('after', desk);
      await desk.context().close();
    },
  },
  // E6. Голос помощника: у реплики помощника кнопка «Прослушать», звук приходит со стенда и сам не включается
  assistant_voice: {
    title: 'E6 Голос помощника', flags: ['assistant_voice'],
    async run({ page, code, shot, note }) {
      let auto = 0;
      page.on('response', (r) => { if (r.url().includes('/api/speech/')) auto += 1; });
      await openTransfer(page, code);
      await op('POST', `/api/stage/${code}/call`, { on_call: true });
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
      await page.fill(tid('input-amount'), '1500000');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('chat-assistant'), { timeout: 90000 });
      await shot('before');
      await page.waitForSelector(tid('chat-listen'), { timeout: 30000 });
      await page.waitForTimeout(1500);
      must(auto === 0, 'звук запросили без нажатия');
      const [clip] = await Promise.all([
        page.waitForResponse((r) => r.url().includes('/api/speech/'), { timeout: 60000 }),
        page.click(tid('chat-listen')),
      ]);
      // Плеер просит запись целиком (200) или кусками (206, Safari). WebKit в Playwright ответ на запрос плеера
      // не показывает (статус 0) — поэтому ту же ссылку проверяем обычным запросом с Range, как её просит Safari.
      const probe = await page.evaluate(async (u) => {
        const part = await fetch(u, { headers: { Range: 'bytes=0-1' } });
        const whole = await fetch(u);
        return { part: part.status, range: part.headers.get('content-range') || '', type: whole.headers.get('content-type') || '',
                 status: whole.status, size: (await whole.arrayBuffer()).byteLength };
      }, clip.url());
      must([0, 200, 206].includes(clip.status()), `плеер получил ${clip.status()}`);
      must(probe.status === 200 && /audio\/mpeg/.test(probe.type), `звук: ${probe.status} ${probe.type}`);
      must(probe.part === 206 && /^bytes 0-1\/\d+$/.test(probe.range), `нет ответа кусками для Safari: ${probe.part} ${probe.range}`);
      must(probe.size > 8000, `слишком короткая запись: ${probe.size} байт`);
      await page.locator(tid('chat-listen')).scrollIntoViewIfNeeded();
      note(`mp3 ${Math.round(probe.size / 1024)} КБ, кусками (206) отдаётся`);
      await shot('after');
    },
  },
  // E7. «Сейф»: клиент задаёт сумму; перевод знакомому, который затронул бы сейф, уходит на паузу на 24 часа
  safe: {
    title: 'E7 «Сейф»', flags: ['safe'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      await page.click(tid('tile-safe'));
      await page.waitForSelector(tid('safe-amount'), { timeout: 30000 });
      await shot('before');
      const balance = Math.round(Number((await (await page.request.get(`${BASE}/api/me`, {
        headers: { Authorization: `Token ${await page.evaluate(() => localStorage.getItem('sabyr.token'))}` },
      })).json()).account.balance));
      await page.fill(tid('safe-amount'), String(balance - 10000));
      await page.click(tid('safe-save'));
      await page.waitForFunction((sel) => /\d/.test(document.querySelector(sel)?.textContent || ''), tid('safe-current'), { timeout: 30000 });
      await shot('set');
      // уменьшение — только через сутки
      await page.fill(tid('safe-amount'), '1000');
      await page.click(tid('safe-save'));
      await page.waitForSelector(tid('safe-pending'), { timeout: 30000 });
      // кнопка на мгновение выключена, пока экран сохраняет предыдущее действие, — нажимаем, пока плашка не уйдёт
      for (let k = 0; k < 5 && await page.$(tid('safe-pending')); k++) {
        await page.click(tid('safe-cancel-change')).catch(() => {});
        await page.waitForSelector(tid('safe-pending'), { state: 'detached', timeout: 6000 }).catch(() => {});
      }
      must(!(await page.$(tid('safe-pending'))), 'отмена уменьшения сейфа не сработала');
      await page.click(tid('back'));
      // 14 000 ₸ знакомому получателю: без сейфа проходит сразу, с сейфом — пауза на сутки
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('recent-recipient'), { timeout: 30000 });
      await page.locator(tid('recent-recipient')).first().click();
      await page.fill(tid('input-amount'), '14000');
      await page.click(tid('transfer-continue'));
      await page.waitForSelector(tid('reasons'), { timeout: 60000 });
      const first = (await reasonTexts(page))[0] || '';
      must(/сейф/i.test(first), `первая причина не про сейф: «${first}»`);
      const timer = (await page.textContent(tid('cooldown-timer'))).trim();
      must(/^23:\d\d:\d\d$/.test(timer), `пауза не сутки: ${timer}`);
      note(`пауза ${timer}; ${first.slice(0, 80)}`);
      await page.locator(tid('cooldown-timer')).scrollIntoViewIfNeeded();
      await shot('after');
    },
  },
  // E8 + E9. Сводка схем и кнопки аналитика: кабинет банка показывает схему остановленного перевода и хранит метку
  scheme_summary: {
    title: 'E8 Сводка схем + E9 Кнопки аналитика', flags: ['scheme_summary', 'analyst_labels'],
    async run({ page, browser, code, shot, note }) {
      await stoppedTransfer(page, code);
      const desk = await deskPage(browser, '/stage/bank.html');
      await desk.waitForSelector('#feed .an button[data-label="confirmed"]', { timeout: 30000 });
      await shot('before', desk);
      await desk.click('#feed .an button[data-label="confirmed"]');
      await desk.waitForSelector('#feed .an button.on[data-label="confirmed"]', { timeout: 15000 });
      const sum = (await desk.textContent('#an-sum')).trim();
      must(/подтверждено 1/.test(sum) && /100%/.test(sum), `итог меток: «${sum}»`);
      await desk.reload();                                           // метка сохранена на сервере
      await desk.waitForSelector('#feed .an button.on[data-label="confirmed"]', { timeout: 30000 });
      await shot('labels', desk);
      await desk.click('#tabs [data-tab="schemes"]');
      await desk.waitForSelector('#pane-schemes:not(.hidden) .sc-row', { timeout: 15000 });
      const text = (await desk.textContent('#sc-list')).replace(/\s+/g, ' ');
      must(/остановил близкий: 1/.test(text), 'в сводке нет исхода «остановил близкий»');
      must(/подтверждено 1/.test(text), 'метка аналитика не попала в сводку');
      must(!/KZ\d\d/.test(text) && !/Гульнара/.test(text), 'в сводке есть номер счёта или имя');
      note((await desk.textContent('.sc-row h3')).trim());
      await shot('after', desk);
      await desk.context().close();
    },
  },
  // E10. SDK: «чужое приложение» из примера проверяет перевод и показывает экран паузы тремя вызовами
  sdk: {
    title: 'E10 SDK', flags: [],
    async run({ page, ctx, code, shot, note }) {
      await openTransfer(page, code);                      // сессия «на экране» — у приложения; пример входит в свою
      const host = await ctx.newPage();
      await host.goto(`${BASE}/sdk/example/?code=${code}`, { timeout: 60000 });
      await host.waitForFunction(() => document.getElementById('account').value.length > 10, null, { timeout: 30000 });
      await host.check('#call');
      await shot('before', host);
      await host.click('#form button');
      await host.waitForSelector('#sabyr .sabyr[data-status="cooldown"]', { timeout: 60000 });
      must((await host.$$('#sabyr .sabyr-reasons li')).length === 3, 'на экране паузы не три причины');
      must(await host.isDisabled('#sabyr [data-sabyr="confirm"]'), 'подтверждение доступно во время паузы');
      must(/\d\d:\d\d/.test(await host.textContent('#sabyr [data-sabyr="left"]')), 'нет таймера паузы');
      await shot('pause', host);
      await host.click('#sabyr [data-sabyr="cancel"]');
      await host.waitForSelector('#sabyr .sabyr[data-status="cancelled"]', { timeout: 30000 });
      const result = (await host.textContent('#result')).trim();
      must(/остановлен/i.test(result), `итог примера: «${result}»`);
      note(result);
      await shot('after', host);
      await host.close();
    },
  },
  // B5. «Прошло без вопросов»: счётчик кабинета банка считает настоящие переводы стенда
  no_questions_rate: {
    title: 'B5 «Прошло без вопросов»', flags: ['no_questions_rate'],
    async run({ page, browser, code, shot, note }) {
      await openTransfer(page, code);
      const desk = await deskPage(browser, '/stage/bank.html');
      await desk.waitForSelector('#c-clean:not(.hidden)', { timeout: 30000 });
      await shot('before', desk);                                 // переводов ещё нет — доли нет
      // обычный перевод знакомому получателю: без звонка, небольшая сумма — должен пройти без паузы
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('recent-recipient'), { timeout: 30000 });
      await page.fill(tid('input-amount'), '5000');
      await page.locator(tid('recent-recipient')).first().click();
      await page.click(tid('transfer-continue'));
      let data;
      for (let i = 0; i < 10; i++) {
        await sleep(2000);
        data = await op('GET', `/api/stage/${code}/bank`);
        if (data.no_questions && data.no_questions.checked >= 1) break;
      }
      must(data.no_questions && data.no_questions.checked >= 1, 'счётчик не увидел перевод');
      must(data.no_questions.passed >= 1, 'обычный перевод знакомому получателю не прошёл без вопросов');
      await desk.waitForFunction(() => /%/.test(document.getElementById('n-clean').textContent), null, { timeout: 30000 });
      note(`проверено ${data.no_questions.checked}, без вопросов ${data.no_questions.passed}, доля ${data.no_questions.share}%`);
      await shot('after', desk);
      await desk.context().close();
    },
  },
  // Повтор проверки при обрыве связи: ответ на проверку перевода теряется дважды — приложение повторяет само,
  // на экране «Проверяем…», а перевод, запрос доверенному лицу и запись в журнале остаются одни
  auto_retry: {
    title: 'Повтор проверки при обрыве связи', flags: ['auto_retry'],
    async run({ page, code, shot, note }) {
      await openTransfer(page, code);
      await op('POST', `/api/stage/${code}/call`, { on_call: true });
      await page.click(tid('tile-transfer'));
      await page.waitForSelector(tid('signals-note'), { timeout: 30000 });
      await page.fill(tid('input-amount'), '1500000');
      const tries = [];
      await page.route('**/api/transfers/check', async (route) => {
        const n = tries.push({ key: route.request().headers()['idempotency-key'] || '', at: Date.now() });
        if (n === 1) {
          // обрыв посреди проверки: запрос до сервера дошёл и выполняется, а приложение ответа уже не получит
          route.fetch({ timeout: 60000 }).catch(() => undefined);
          await sleep(700);
          await route.abort('connectionreset');
        } else if (n === 2) {
          // обрыв после проверки: сервер ответил, ответ потерялся по дороге
          await route.fetch({ timeout: 60000 }).catch(() => undefined);
          await route.abort('connectionreset');
        } else {
          await route.continue();
        }
      });
      // первый вопрос помощника тоже теряется один раз: сервер ответил, ответ не дошёл
      let chatTries = 0;
      await page.route('**/api/assistant/message', async (route) => {
        chatTries += 1;
        if (chatTries === 1) {
          await route.fetch({ timeout: 60000 }).catch(() => undefined);
          await route.abort('connectionreset');
        } else {
          await route.continue();
        }
      });
      await shot('before');
      await page.click(tid('transfer-continue'));
      // пока идут повторы, клиент видит шаги проверки, а не ошибку
      let sawError = false;
      const watch = setInterval(() => {
        page.$(tid('error-note')).then((el) => { if (el) sawError = true; }).catch(() => undefined);
      }, 250);
      try {
        while (tries.length < 2) await sleep(100);
        await page.waitForSelector(tid('check-steps'), { timeout: 5000 });
        const label = (await page.textContent(tid('transfer-continue'))).trim();
        must(/Проверяем|Тексеріп/.test(label), `на кнопке во время повтора: «${label}»`);
        await shot('retrying');
        await page.waitForSelector(tid('reasons'), { timeout: 60000 });
        await page.waitForSelector(tid('trusted-pending'), { timeout: 30000 });
      } finally {
        clearInterval(watch);
      }
      await page.unroute('**/api/transfers/check');
      must(!sawError, 'во время повтора клиент увидел ошибку');
      // помощник: вопрос появился сам, без «Помощник недоступен», и он один
      await page.waitForSelector(tid('chat-quick-0'), { timeout: 60000 });
      must(!(await page.$(tid('chat-unavailable'))), 'клиент увидел «Помощник недоступен»');
      must(chatTries === 2, `запросов к помощнику: ${chatTries}, ждали 2`);
      await page.unroute('**/api/assistant/message');
      must(tries.length === 3, `запросов проверки: ${tries.length}, ждали 3`);
      must(tries[0].key.length >= 16 && tries.every((t) => t.key === tries[0].key), 'ключ повтора не один и тот же');
      must(tries[1].at - tries[0].at >= 1900 && tries[2].at - tries[1].at >= 1900, 'пауза между повторами меньше 2 с');
      // одна проверка — один перевод, один запрос доверенному лицу, одна запись в журнале
      let bank;
      for (let i = 0; i < 40; i++) {
        bank = await op('GET', `/api/stage/${code}/bank`);
        if (bank.feed.length && bank.feed.every((t) => t.ledger_records >= 1)) break;
        await sleep(1000);
      }
      must(bank.feed.length === 1 && bank.counters.checked === 1, `переводов в кабинете банка: ${bank.feed.length}`);
      must(bank.feed[0].ledger_records === 1, `записей в журнале: ${bank.feed[0].ledger_records}`);
      must(bank.feed[0].trusted && bank.feed[0].trusted.status === 'pending', 'нет запроса доверенному лицу');
      must(bank.feed[0].assistant_turns === 1, `вопросов помощника: ${bank.feed[0].assistant_turns}`);
      note(`запросов 3, ключ один; переводов 1, записей в журнале 1; паузы ${tries[1].at - tries[0].at} и ${tries[2].at - tries[1].at} мс`);
      await shot('after');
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
          browser.sabyrPhone = true;   // настоящий телефонный Chrome: страницы ведущего открываются отдельным браузером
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
        // target — страница ведущего (кабинет банка, досье), если снимок не с телефона
        const shot = async (n, target = page, fullPage = false) => {
          const file = `${slug}-${n}.png`;
          await sleep(700);   // дать закончиться анимации появления
          await target.screenshot({ path: path.join(OUT, file), fullPage }).catch(() => undefined);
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
