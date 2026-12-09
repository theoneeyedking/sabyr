/* eslint-disable no-console */
// Запасная запись живого демо: экран сцены и телефон добровольца рядом, весь сценарий показа.
// Итог — docs/backup/sabyr-demo.mp4 (показать с ноутбука, если на площадке не работает ничего).
//
//   STAGE_URL=http://localhost:18080 STAGE_KEY=… node e2e/record_backup.js
//
// Идёт через демо-сессию (как доброволец по QR), поэтому исходных героев не трогает и после записи
// сам нажимает «Сбросить демо». Настоящие запросы к LLM — около 4. Нужны playwright и ffmpeg.
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('playwright');

const BASE = (process.env.STAGE_URL || 'http://localhost:18080').replace(/\/+$/, '');
const KEY = process.env.STAGE_KEY || '';
const OUT = process.env.BACKUP_OUT || path.join(__dirname, '..', '..', 'docs', 'backup', 'sabyr-demo.mp4');
const STAGE = { width: 1440, height: 810 };
const PHONE = { width: 412, height: 916 };
const tid = (id) => `[data-testid="${id}"]`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function op(method, p, body) {
  const r = await fetch(BASE + p, {
    method, headers: { 'X-Stage-Key': KEY, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(30000),
  });
  const d = await r.json().catch(() => null);
  if (!r.ok) { const e = new Error(`${method} ${p} → ${r.status}`); e.status = r.status; throw e; }
  return d;
}

async function main() {
  if (!KEY) throw new Error('Нужен STAGE_KEY');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sabyr-backup-'));
  const { code } = await op('GET', '/api/stage/current');
  await op('POST', `/api/stage/${code}/reset`);
  await op('POST', `/api/stage/${code}/settings`, { view: 'scene' });
  const browser = await chromium.launch();
  try {
    // ---------- экран сцены (проектор) ----------
    const sCtx = await browser.newContext({ viewport: STAGE, locale: 'ru-RU', recordVideo: { dir: path.join(tmp, 's'), size: STAGE } });
    const stage = await sCtx.newPage();
    const s0 = Date.now();
    await stage.goto(`${BASE}/stage/#key=${encodeURIComponent(KEY)}`);
    await stage.waitForSelector('#qr, .qr, canvas, svg', { timeout: 30000 }).catch(() => {});
    await stage.mouse.click(700, 40); // жест для звука — как щелчок ведущего по экрану сцены; подсказка о звуке уходит
    await sleep(4000); // QR и три шага

    // ---------- телефон добровольца ----------
    const pCtx = await browser.newContext({
      viewport: PHONE, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'ru-RU',
      recordVideo: { dir: path.join(tmp, 'p'), size: PHONE },
    });
    const phone = await pCtx.newPage();
    const p0 = Date.now();
    await phone.goto(`${BASE}/demo/${code}`);
    await phone.waitForSelector(tid('screen-home'), { timeout: 60000 });
    console.log('  доброволец вошёл по ссылке из QR');
    await sleep(3500);

    await op('POST', `/api/stage/${code}/call`, { on_call: true });
    await sleep(2500);
    await phone.click(tid('tile-transfer'));
    await phone.waitForSelector(tid('input-account'), { timeout: 30000 });
    await sleep(1500);
    await phone.locator(tid('input-amount')).last().pressSequentially('1500000', { delay: 140 });
    await sleep(1200);
    const t = Date.now();
    await phone.click(tid('transfer-continue'));
    await phone.waitForSelector(tid('reasons'), { timeout: 60000 });
    console.log(`  пауза Sabyr через ${((Date.now() - t) / 1000).toFixed(1)} с`);
    await sleep(7000);

    // помощник: первый вопрос и ответ клиента
    await phone.waitForSelector(tid('chat-assistant'), { timeout: 60000 });
    await phone.locator(tid('assistant-chat')).last().evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'start' }));
    await sleep(4500);
    await phone.click(tid('chat-quick-0'));
    await phone.waitForFunction(() => document.querySelectorAll('[data-testid="chat-assistant"]').length >= 2, null, { timeout: 60000 });
    await phone.locator(tid('chat-assistant')).last().evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'center' }));
    console.log('  помощник ответил');
    await sleep(6000);
    await phone.locator(tid('reasons')).last().evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'start' }));
    await sleep(2500);

    // доверенное лицо отклоняет (с пульта)
    await op('POST', `/api/stage/${code}/call`, { on_call: false });
    await sleep(2000);
    await op('POST', `/api/stage/${code}/trusted`, { decision: 'decline' });
    await phone.waitForSelector(tid('final-declined'), { timeout: 60000 });
    console.log('  отказ доверенного лица на телефоне');

    // второй акт: ждём, пока отметка попадёт в блок
    const a0 = Date.now();
    for (;;) {
      try { await op('POST', `/api/stage/${code}/second-act`); break; } catch (e) {
        if (e.status !== 409 || Date.now() - a0 > 60000) throw e;
        await sleep(700);
      }
    }
    console.log(`  второй акт через ${((Date.now() - a0) / 1000).toFixed(1)} с после отказа`);
    await sleep(9000);

    // кабинет банка
    await op('POST', `/api/stage/${code}/settings`, { view: 'bank' });
    await sleep(8000);
    await op('POST', `/api/stage/${code}/settings`, { view: 'scene' });
    await sleep(2500);

    const sVideo = await stage.video().path();
    const pVideo = await phone.video().path();
    await sCtx.close();
    await pCtx.close();

    // Сборка: сцена слева, телефон справа, кадр 1920×1080. Телефон начал запись позже — сдвигаем на эту разницу.
    const delay = ((p0 - s0) / 1000).toFixed(2);
    fs.mkdirSync(path.dirname(OUT), { recursive: true });
    execFileSync('ffmpeg', ['-y', '-v', 'error', '-i', sVideo, '-i', pVideo, '-filter_complex',
      `[0:v]fps=30,scale=${STAGE.width}:${STAGE.height}[s];`
      + `[1:v]fps=30,tpad=start_duration=${delay}:color=0x0B1020,scale=-2:${STAGE.height}[p];`
      + '[s][p]hstack=inputs=2:shortest=1,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x0B1020[v]',
      '-map', '[v]', '-an', '-c:v', 'libx264', '-preset', 'slow', '-crf', '22', '-pix_fmt', 'yuv420p',
      '-movflags', '+faststart', OUT]);
    const sec = execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', OUT]).toString().trim();
    console.log(`Готово: ${OUT} — ${Number(sec).toFixed(0)} с, ${(fs.statSync(OUT).size / 1048576).toFixed(1)} МБ`);
  } finally {
    await browser.close();
    await op('POST', `/api/stage/${code}/settings`, { view: 'scene' }).catch(() => {});
    await op('POST', `/api/stage/${code}/reset`).catch(() => {});
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

main().catch((e) => { console.error('Запись остановлена:', e.message); process.exit(1); });
