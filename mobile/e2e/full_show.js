/* eslint-disable no-console */
// Полный показ через режиссёра (/stage/director.html): двенадцать сцен по порядку, как на сцене.
// Робот — «ведущий»: нажимает Пробел в окне режиссёра по плану времени. Второй робот — доброволец из жюри
// с телефоном (входит по адресу из QR), третий — телефон близкого (Данияр). Окно проектора и телефон
// записываются на видео; для каждой сцены — снимки проектора, телефона и окна ведущего.
//
//   STAGE_URL=<адрес из QR> DIRECTOR_URL=http://localhost:18080 STAGE_KEY=… node e2e/full_show.js
//
//   SHOW_SIZE=1024x768|1280x720 — размер окна проектора (по умолчанию 1280x720)
//   SHOW_OUT=/out               — куда сложить видео, снимки и result.json
//   SHOW_NET=1                  — плохая сеть: задержка 150 мс и потери 2 % (tc netem, контейнеру нужен NET_ADMIN),
//                                 в сцене 4 телефон на 10 с теряет связь
//   SHOW_BACKUP=3,5             — в этих сценах ведущий нажимает «Запасной кадр» (клавиша B) и возвращает живую картинку
//   SHOW_SKIP=1,2,11,12         — отладка: эти сцены не выдерживать по времени (показ не считается чистым)
//
// Показ «чистый», если каждое событие сцены пришло до её планового конца (+3 с), на страницах нет ошибок,
// подсказка «нажмите B» не понадобилась и общий таймер не вышел за 5:00. Настоящих запросов к LLM — 2–3.
const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { chromium, devices } = require('playwright');

const PUBLIC = (process.env.STAGE_URL || 'http://localhost:18080').replace(/\/+$/, '');
const LOCAL = (process.env.DIRECTOR_URL || PUBLIC).replace(/\/+$/, '');
const KEY = process.env.STAGE_KEY || '';
const OUT = process.env.SHOW_OUT || path.join(__dirname, 'show-out');
const [W, H] = (process.env.SHOW_SIZE || '1280x720').split('x').map(Number);
const NET = !!process.env.SHOW_NET;
const BACKUP_AT = (process.env.SHOW_BACKUP || '').split(',').filter(Boolean).map(Number);
const SKIP = (process.env.SHOW_SKIP || '').split(',').filter(Boolean).map(Number);
const PHONE = process.env.SHOW_PHONE || 'Pixel 7';
const tid = (id) => `[data-testid="${id}"]`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sh = (cmd) => execSync(cmd, { stdio: ['ignore', 'pipe', 'pipe'] }).toString();
const hashKey = `#key=${encodeURIComponent(KEY)}`;

const defects = [];
const notes = [];
const clean = (text) => String(text).split(KEY).join('…').split(encodeURIComponent(KEY)).join('…');
const defect = (scene, raw) => { const text = clean(raw); defects.push({ scene, text }); console.log(`  ✗ сцена ${scene}: ${text}`); };
const ok = (scene, text) => { notes.push({ scene, text }); console.log(`  ✓ сцена ${scene}: ${text}`); };

async function op(method, p, body) {
  const r = await fetch(LOCAL + p, {
    method, headers: { 'X-Stage-Key': KEY, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(30000),
  });
  const d = await r.json().catch(() => null);
  if (!r.ok) { const e = new Error(`${method} ${p} → ${r.status}`); e.status = r.status; throw e; }
  return d;
}

function shapeNetwork(on) {
  const dev = sh("ip route show default | awk '{print $5; exit}'").trim();
  sh(`tc qdisc del dev ${dev} root 2>/dev/null || true`);
  sh('iptables -F INPUT; iptables -F OUTPUT');
  if (!on) return;
  sh(`tc qdisc add dev ${dev} root netem delay 150ms 20ms loss 2%`);
  sh('iptables -A INPUT -m statistic --mode random --probability 0.02 -j DROP');
}

async function main() {
  if (!KEY) throw new Error('Нужен STAGE_KEY');
  fs.mkdirSync(OUT, { recursive: true });
  const speech = await (await fetch(`${LOCAL}/stage/show-speech.json`)).json();
  const plan = Object.fromEntries(speech.scenes.map((s) => [s.n, s]));
  const { code, lang: langBefore } = await op('GET', '/api/stage/current');
  const flagsBefore = (await op('GET', '/api/stage/flags')).flags.filter((x) => x.enabled).map((x) => x.key);
  console.log(`Полный показ: проектор ${W}×${H}, телефон ${PHONE}, зал — ${PUBLIC}${NET ? ', плохая сеть' : ''}`);

  const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  const errors = [];
  const watch = (page, name) => {
    page.on('pageerror', (e) => errors.push(`${name}: ${String(e.message || e).slice(0, 160)}`));
    page.on('crash', () => errors.push(`${name}: страница упала`));
  };
  let failed = null;
  const result = { size: `${W}x${H}`, phone: PHONE, net: NET ? '150 мс, потери 2 %, обрыв 10 с в сцене 4' : 'обычная', scenes: [] };
  try {
    // ---------- ноутбук ведущего: окно режиссёра и окно проектора (один браузер — они общаются напрямую) ----------
    const lap = await browser.newContext({ viewport: { width: W, height: H }, locale: 'ru-RU', recordVideo: { dir: path.join(OUT, 'v-proj'), size: { width: W, height: H } } });
    const director = await lap.newPage();
    watch(director, 'режиссёр');
    director.on('dialog', (d) => d.accept());
    await director.setViewportSize({ width: 1440, height: 900 });
    await director.goto(`${LOCAL}/stage/director.html?rehearsal${hashKey}`);
    await director.waitForFunction(() => window.SabyrDirector && document.getElementById('live').classList.contains('ok'), null, { timeout: 30000 });
    // «Подготовить показ»: флаги, казахский язык, сброс демо
    if (await director.isVisible('#gate-on')) await director.click('#gate-on');
    await director.waitForSelector('#main:not([hidden])', { timeout: 15000 });
    await director.click('#prepare');
    await director.waitForFunction(() => [...document.querySelectorAll('#log li')].some((li) => /демо сброшено/.test(li.textContent)), null, { timeout: 60000 });
    // список флагов перерисовывается после отдельного запроса — ждём его, а не читаем сразу после сброса
    await director.waitForFunction(() => { const li = [...document.querySelectorAll('#flags li')]; return li.length && li.every((x) => x.classList.contains('on') || /по желанию/.test(x.textContent)); }, null, { timeout: 10000 }).catch(() => {});
    const flagsOff = await director.$$eval('#flags li', (els) => els.filter((li) => !li.classList.contains('on') && !/по желанию/.test(li.textContent)).map((li) => li.textContent));
    if (flagsOff.length) defect(0, `после подготовки выключены флаги: ${flagsOff.join(', ')}`);

    const proj = await lap.newPage();
    watch(proj, 'проектор');
    const v0 = Date.now();                                   // начало записи проектора
    await proj.goto(`${LOCAL}/stage/show.html${hashKey}`);
    await proj.mouse.click(W / 2, 10);                        // жест для звука
    await director.waitForFunction(() => document.getElementById('proj').classList.contains('ok'), null, { timeout: 20000 });
    await sleep(3000);                                        // слайды и экран сцены догружаются

    // ---------- телефоны ----------
    const dev = devices[PHONE];
    const jurorCtx = await browser.newContext({ ...dev, locale: 'ru-RU', recordVideo: { dir: path.join(OUT, 'v-phone'), size: dev.viewport } });
    const juror = await jurorCtx.newPage();
    watch(juror, 'телефон добровольца');
    const p0 = Date.now();
    await juror.goto('about:blank');
    const trustedCtx = await browser.newContext({ ...devices['iPhone 13'], locale: 'ru-RU' });
    const trusted = await trustedCtx.newPage();
    watch(trusted, 'телефон близкого');

    if (NET) shapeNetwork(true);

    // ---------- ход показа ----------
    const layer = () => proj.evaluate(() => [...document.querySelectorAll('.layer.on')].map((el) => el.id).join(','));
    const slide = () => proj.frameLocator('#deck').locator('.slide.on').first().getAttribute('id', { timeout: 4000 }).catch(() => null);
    const tap = async (n, id) => juror.click(tid(id), { timeout: 10000 }).catch((e) => defect(n, `нажатие ${id}: ${e.message.split('\n').slice(0, 6).join(' | ').slice(0, 400)}`));
    const press = (k) => director.keyboard.press(k);
    const shots = async (n, tag = '') => {
      const file = (who) => path.join(OUT, `scene-${String(n).padStart(2, '0')}${tag}-${who}.png`);
      await proj.screenshot({ path: file('projector'), timeout: 6000 }).catch(() => defect(n, 'окно проектора не отвечает (снимок не сделан)'));
      await juror.screenshot({ path: file('phone'), timeout: 6000 }).catch(() => {});
      await director.screenshot({ path: file('director'), timeout: 6000 }).catch(() => {});
    };
    let t0 = 0;
    const now = () => (Date.now() - t0) / 1000;
    /** Событие сцены: ждём его не дольше, чем до планового конца сцены + запас; опоздание — дефект. */
    const expect = async (n, title, fn, extra = 3) => {
      const started = now();
      const budget = Math.max(2, plan[n].end + extra - started);
      try {
        await fn(budget * 1000);
        ok(n, `${title} — на ${now().toFixed(1)} с показа (${(now() - started).toFixed(1)} с)`);
        return true;
      } catch (e) {
        defect(n, `${title}: не дождались за ${budget.toFixed(0)} с (${String(e.message).split('\n')[0].slice(0, 90)})`);
        return false;
      }
    };
    const hintSeen = {};
    const pollHint = setInterval(async () => {
      try {
        const st = await director.evaluate(() => ({ n: window.SabyrDirector.state().cur, hint: document.getElementById('hint').classList.contains('on') ? document.getElementById('hint').textContent : '' }));
        if (st.hint && !hintSeen[st.n]) hintSeen[st.n] = st.hint;
      } catch { /* страница закрывается */ }
    }, 500);

    const scene = async (n, body) => {
      const entered = now();
      console.log(`— сцена ${n}: ${plan[n].title} (план ${plan[n].start}–${plan[n].end} с, вошли на ${entered.toFixed(1)} с)`);
      if (BACKUP_AT.includes(n)) {                          // проверка запасного кадра: одна клавиша, метка «запись»
        await sleep(1500);
        await press('KeyB');
        await sleep(2500);
        const st = await proj.evaluate(() => ({ badge: document.getElementById('badge').classList.contains('on'), layer: [...document.querySelectorAll('.layer.on')].map((el) => el.id).join(','), playing: !document.getElementById('video').paused, missing: getComputedStyle(document.getElementById('novideo')).display !== 'none' }));
        if (!st.badge || st.layer !== 'video-wrap') defect(n, `запасной кадр не показан (слой ${st.layer}, метка ${st.badge})`);
        else if (st.missing) defect(n, 'запасной кадр: записи этой сцены нет');
        else if (!st.playing) defect(n, 'запасной кадр: запись не играет');
        else ok(n, 'запасной кадр показан одной клавишей, на проекторе метка «запись»');
        await shots(n, '-backup');
        await press('KeyB');
        await sleep(500);
      }
      await body();
      const mid = Math.max(0, (plan[n].start + plan[n].end) / 2 - now());
      await sleep(Math.min(mid, 4) * 1000);
      await shots(n);
      const wait = plan[n].end - now();                      // держим план: ведущий договаривает фразу сцены
      if (wait > 0 && SKIP.includes(n)) t0 -= wait * 1000;   // отладка: время «прошло»
      else if (wait > 0) await sleep(wait * 1000);
      result.scenes.push({ n, title: plan[n].title, plan_start: plan[n].start, plan_end: plan[n].end, start: Math.round(entered * 10) / 10, end: Math.round(now() * 10) / 10 });
      await press('Space');
      await sleep(250);
    };

    await press('Space');                                     // сцена 1, пошёл таймер
    t0 = Date.now();
    result.video_offset = (t0 - v0) / 1000;
    result.phone_offset = (t0 - p0) / 1000;

    await scene(1, async () => {
      await sleep(3000);
      if ((await layer()) !== 'deck') defect(1, `на проекторе не слайды (${await layer()})`);
      // страница со сценой бывает занята отрисовкой и отвечает не сразу: спрашиваем до трёх раз, прежде чем считать дефектом
      let first = await slide();
      for (let k = 0; k < 2 && first !== 's-story'; k++) { await sleep(500); first = await slide(); }
      if (first !== 's-story') defect(1, `слайд ${first} вместо s-story`);
      if (SKIP.includes(1)) return;
      await sleep(Math.max(0, 30 - now()) * 1000);
      if ((await slide()) !== 's-scale') defect(1, `на 30-й секунде слайд ${await slide()} вместо s-scale`); else ok(1, 'слайды «Гульнара» → «Масштаб» сменились сами');
    });
    await scene(2, async () => {
      await sleep(2000);
      if ((await slide()) !== 's-exists') defect(2, `слайд ${await slide()} вместо s-exists`); else ok(2, 'слайд «Что уже есть»');
    });
    await scene(3, async () => {
      await sleep(1500);
      if ((await layer()) !== 'stage') defect(3, `на проекторе не экран сцены (${await layer()})`);
      const qr = await proj.frameLocator('#stage').locator('#qr svg, #qr canvas, #qr img').count().catch(() => 0);
      if (!qr) defect(3, 'на экране сцены нет QR'); else ok(3, 'экран сцены с QR на проекторе');
      await expect(3, 'доброволец вошёл по адресу из QR', async (ms) => {
        await juror.goto(`${PUBLIC}/demo/${code}`, { timeout: ms });
        await juror.waitForSelector(tid('screen-home'), { timeout: ms });
      });
      await trusted.goto(`${PUBLIC}/demo/${code}/trusted${hashKey}`).catch(() => {});
      await sleep(1500);
      await press('Enter');                                   // «Идёт звонок»
      await expect(3, 'баннер «Банк вам сейчас не звонит» на телефоне', (ms) => juror.waitForSelector(tid('bank-not-calling'), { timeout: ms }));
    });
    await scene(4, async () => {
      // вход в сцену: режиссёр сам «кладёт трубку»
      await tap(4, 'tile-transfer');
      await juror.waitForSelector(tid('input-amount'), { timeout: 15000 }).catch(() => defect(4, 'экран перевода не открылся'));
      await juror.locator(tid('input-amount')).last().pressSequentially('1500000', { delay: 90, timeout: 10000 }).catch((e) => defect(4, `сумма: ${e.message.split('\n')[0]}`));
      if (NET) { await jurorCtx.setOffline(true); console.log('    телефон без связи на 10 с'); await sleep(10000); await jurorCtx.setOffline(false); }
      await sleep(600);
      const t = Date.now();
      await tap(4, 'transfer-continue');
      const paused = await expect(4, 'экран паузы с причинами', (ms) => juror.waitForSelector(tid('reasons'), { timeout: ms }), NET ? 15 : 3);
      if (paused) {
        result.pause_ms = Date.now() - t;
        const reasons = await juror.$$eval(tid('reason'), (els) => els.map((el) => el.textContent));
        if (reasons.length < 3) defect(4, `причин ${reasons.length}, нужно три`); else ok(4, `причин: ${reasons.length}`);
        const kz = /[әғқңөұүһі]/i.test(reasons.join(' '));
        if (!kz) defect(4, 'причины не на казахском'); else ok(4, 'причины на казахском');
        await expect(4, 'блок «что вам скажут дальше»', (ms) => juror.waitForSelector(tid('next-steps'), { timeout: ms }));
        const mirror = await proj.frameLocator('#stage').locator('#mirror:not(.hidden)').count().catch(() => 0);
        if (!mirror) defect(4, 'на экране сцены нет зеркала телефона'); else ok(4, 'телефон добровольца виден на проекторе');
      }
    });
    await scene(5, async () => {
      await expect(5, 'вопрос помощника', (ms) => juror.waitForSelector(tid('chat-assistant'), { timeout: ms }));
      await juror.locator(tid('assistant-chat')).last().evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'start' })).catch(() => {});
      await sleep(5000);
      await tap(5, 'chat-quick-0');
      await expect(5, 'ответ помощника на реплику клиента', (ms) => juror.waitForFunction(() => document.querySelectorAll('[data-testid="chat-assistant"]').length >= 2, null, { timeout: ms }));
      await juror.locator(tid('chat-assistant')).last().evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'center' })).catch(() => {});
    });
    await scene(6, async () => {
      // «Данияр: отклонить» режиссёр нажимает сам на 8-й секунде сцены
      await expect(6, 'отказ близкого дошёл до телефона', (ms) => juror.waitForSelector(tid('final-declined'), { timeout: ms }));
      await expect(6, 'запись об отказе попала в блок реестра', async (ms) => {
        const until = Date.now() + ms;
        for (;;) {
          const st = await op('GET', `/api/stage/${code}`);
          const recs = st.pinned?.ledger?.records || [];
          if (st.pinned?.ledger?.flagged && recs.length && recs.every((r) => r.status === 'done')) return;
          if (Date.now() > until) throw new Error('записи реестра ещё в очереди');
          await sleep(500);
        }
      }, 10);
    });
    await scene(7, async () => {
      await sleep(2500);
      if ((await layer()) !== 'frame') defect(7, `на проекторе не кабинет банка (${await layer()})`);
      const f = proj.frameLocator('#frame');
      const rows = await f.locator('#pane-feed:not(.hidden) li, #pane-feed:not(.hidden) tr').count().catch(() => 0);
      if (!rows) defect(7, 'лента кабинета банка пуста'); else ok(7, `лента кабинета банка: строк ${rows}`);
      await sleep(Math.max(0, plan[7].start + 12.5 - now()) * 1000);
      await shots(7, '-graph');
      const graph = await f.locator('#pane-graph:not(.hidden)').count().catch(() => 0);
      if (!graph) defect(7, 'граф связей не открылся'); else ok(7, 'граф связей открыт');
    });
    await scene(8, async () => {
      await expect(8, 'досье спора на проекторе', (ms) => proj.frameLocator('#frame').locator('#verdict').waitFor({ timeout: ms }));
    });
    await scene(9, async () => {
      await expect(9, 'журнал теневого режима на проекторе', (ms) => proj.frameLocator('#frame').locator('#pane-shadow:not(.hidden)').waitFor({ timeout: ms }));
      const text = await proj.frameLocator('#frame').locator('#pane-shadow').innerText().catch(() => '');
      if (!/₸/.test(text)) defect(9, 'в теневом режиме нет суммы «остановил бы…»'); else ok(9, text.split('\n').find((l) => /₸/.test(l)).trim().slice(0, 90));
    });
    await scene(10, async () => {
      if ((await layer()) !== 'phone-wrap') { await sleep(800); if ((await layer()) !== 'phone-wrap') defect(10, `на проекторе не телефон получателя (${await layer()})`); }
      await expect(10, 'предупреждение Sabyr для владельца счёта', (ms) => proj.frameLocator('#phone').locator(tid('recipient-guard')).waitFor({ timeout: ms }));
    });
    await scene(11, async () => {
      await sleep(2500);
      if ((await slide()) !== 's-money') defect(11, `слайд ${await slide()} вместо s-money`);
      if (SKIP.includes(11)) return;
      await sleep(Math.max(0, plan[11].start + 14.5 - now()) * 1000);
      if ((await slide()) !== 's-deploy') defect(11, `слайд ${await slide()} вместо s-deploy`); else ok(11, 'слайды «Деньги» → «Внедрение»');
    });
    await scene(12, async () => {
      await sleep(2500);
      if ((await slide()) !== 's-honest') defect(12, `слайд ${await slide()} вместо s-honest`);
      if (SKIP.includes(12)) return;
      await sleep(Math.max(0, plan[12].start + 12.5 - now()) * 1000);
      if ((await slide()) !== 's-end') defect(12, `слайд ${await slide()} вместо s-end`); else ok(12, 'слайды «Честно» → «Просьба»');
    });
    result.total = Math.round(now() * 10) / 10;
    clearInterval(pollHint);
    await director.waitForSelector('#report:not([hidden])', { timeout: 10000 }).catch(() => defect(13, 'итог показа в окне ведущего не появился'));
    await sleep(1500);
    await director.screenshot({ path: path.join(OUT, 'scene-13-director.png') });
    if (SKIP.length) defect(0, `отладочный прогон: сцены ${SKIP.join(', ')} пропущены по времени`);
    if (result.total > speech.limit) defect(13, `показ ${result.total} с — больше ${speech.limit} с`); else ok(13, `весь показ ${result.total} с из ${speech.limit}`);
    for (const [n, text] of Object.entries(hintSeen)) if (!BACKUP_AT.includes(Number(n))) defect(Number(n), `подсказка ведущему: ${text.slice(0, 80)}`);
    const logErrors = await director.$$eval('#log li.err', (els) => els.map((li) => li.textContent));
    for (const e of logErrors) defect(0, `журнал режиссёра: ${e.slice(0, 140)}`);
    for (const e of [...new Set(errors)]) defect(0, `ошибка страницы — ${e}`);

    if (NET) { try { shapeNetwork(false); } catch { /* нет прав */ } }
    result.video = { projector: await proj.video().path(), phone: await juror.video().path() };
    const closing = Promise.all([jurorCtx.close(), trustedCtx.close(), lap.close()]);
    await Promise.race([closing, sleep(30000).then(() => defect(0, 'браузер не закрылся за 30 с — видео может быть обрезано'))]);
  } catch (e) {
    failed = e;
    defect(0, `показ остановлен: ${String(e.message).split('\n')[0]}`);
  } finally {
    if (NET) { try { shapeNetwork(false); } catch { /* нет прав */ } }
    await Promise.race([browser.close(), sleep(15000)]);
    // стенд возвращается как был: вид, язык и флаги (режиссёр на подготовке включил свои)
    await op('POST', `/api/stage/${code}/settings`, { view: 'scene', lang: langBefore || 'ru' }).catch(() => {});
    await op('POST', '/api/stage/flags', { all: true, enabled: false }).catch(() => {});
    for (const key of flagsBefore) await op('POST', '/api/stage/flags', { key, enabled: true }).catch(() => {});
    await op('POST', `/api/stage/${code}/reset`).catch(() => {});
  }
  result.defects = defects;
  result.notes = notes;
  result.clean = defects.length === 0;
  for (const k of Object.keys(result.video || {})) result.video[k] = path.relative(OUT, result.video[k]);
  fs.writeFileSync(path.join(OUT, 'result.json'), JSON.stringify(result, null, 2));
  console.log(defects.length ? `Итог: дефектов ${defects.length}` : `Итог: показ чистый, ${result.total} с`);
  process.exit(failed || defects.length ? 1 : 0);
}

main().catch((e) => { console.error('Показ остановлен:', e.message); process.exit(1); });
