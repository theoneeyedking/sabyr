import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { SabyrError, createSabyr, formatLeft, pauseHtml } from '../sabyr-sdk.js';

/** Подмена fetch: тесты в сеть не ходят. */
function fake(responses) {
  const calls = [];
  const fetch = async (url, init) => {
    calls.push({ url, ...init, body: init.body ? JSON.parse(init.body) : undefined });
    const r = responses.shift();
    return { ok: r.status < 400, status: r.status, json: async () => r.body };
  };
  return { fetch, calls };
}

const PAUSE = {
  transfer_id: 't1', status: 'cooldown', action: 'pause', amount: '1500000.00',
  recipient: { account: 'KZ00', name: 'Ерлан А.', bank: 'Банк А' },
  risk: { score: 96, level: 'high', reasons: [{ code: 'ON_CALL', text: 'Вы <сейчас> говорите по телефону' }, { code: 'SAFE', text: 'Сейф', rule: true }] },
  cooldown_seconds_left: 900, trusted_request: { status: 'pending', trusted_name: 'Данияр Сейткали' },
  can_confirm: false, blockers: ['cooldown'],
};

test('collectSignals: формат API, время в приложении считает SDK', () => {
  const sabyr = createSabyr({ baseUrl: 'http://x', token: 't', fetch: fake([]).fetch });
  const s = sabyr.collectSignals({ onCall: true });
  assert.equal(s.on_call, true);
  assert.equal(s.screen_share, false);
  assert.ok(Number.isInteger(s.session_seconds) && s.session_seconds >= 0);
  assert.equal('recent_call_seconds' in s, false);
  assert.equal(sabyr.collectSignals({ recentCallSeconds: 120 }).recent_call_seconds, 120);
  assert.equal('recent_call_seconds' in sabyr.collectSignals({ onCall: true, recentCallSeconds: 120 }), false);
});

test('checkTransfer: запрос к API с токеном и языком', async () => {
  const { fetch, calls } = fake([{ status: 200, body: PAUSE }]);
  const sabyr = createSabyr({ baseUrl: 'https://bank.kz/', token: 'abc', lang: 'kz', fetch });
  const res = await sabyr.checkTransfer({ recipientAccount: 'KZ00', amount: 1500000, signals: { on_call: true, screen_share: false, session_seconds: 30 } });
  assert.equal(res.action, 'pause');
  assert.equal(calls[0].url, 'https://bank.kz/api/transfers/check');
  assert.equal(calls[0].headers.Authorization, 'Token abc');
  assert.equal(calls[0].headers['Accept-Language'], 'kk');
  assert.deepEqual(calls[0].body, { recipient_account: 'KZ00', amount: '1500000', signals: { on_call: true, screen_share: false, session_seconds: 30 } });
});

test('ошибки сервера и сети — SabyrError с кодом', async () => {
  const bad = createSabyr({ baseUrl: 'http://x', token: 't', fetch: fake([{ status: 404, body: { error: { code: 'recipient_not_found', message: 'нет' } } }]).fetch });
  await assert.rejects(bad.checkTransfer({ recipientAccount: 'X', amount: 1 }), (e) => e instanceof SabyrError && e.code === 'recipient_not_found' && e.status === 404);
  const down = createSabyr({ baseUrl: 'http://x', token: 't', fetch: async () => { throw new Error('offline'); } });
  await assert.rejects(down.checkTransfer({ recipientAccount: 'X', amount: 1 }), (e) => e.code === 'network');
});

test('showPause: перевод с низким риском экран не показывает', async () => {
  const sabyr = createSabyr({ baseUrl: 'http://x', token: 't', fetch: fake([]).fetch });
  assert.equal(await sabyr.showPause({ action: 'allow' }, {}), 'confirmed');
});

test('pauseHtml: причины, таймер, доверенное лицо, кнопка подтверждения закрыта', () => {
  const html = pauseHtml(PAUSE, 'ru');
  assert.match(html, /Перевод на паузе/);
  assert.match(html, /1 500 000 ₸/);
  assert.match(html, /Вы &lt;сейчас&gt; говорите/);          // текст причин экранируется
  assert.match(html, /<small>правило<\/small>/);
  assert.match(html, /15:00/);
  assert.match(html, /Данияр Сейткали — ждём ответа/);
  assert.match(html, /data-sabyr="confirm" disabled/);
  assert.match(pauseHtml(PAUSE, 'kz'), /Аударым үзілісте/);
});

test('pauseHtml: остановленный перевод — без кнопок', () => {
  const html = pauseHtml({ ...PAUSE, status: 'declined', trusted_request: { status: 'declined', trusted_name: 'Данияр' } });
  assert.doesNotMatch(html, /data-sabyr="cancel"/);
  assert.match(html, /Деньги остались на счёте/);
});

test('formatLeft', () => {
  assert.equal(formatLeft(86399), '23:59:59');
  assert.equal(formatLeft(65), '01:05');
  assert.equal(formatLeft(-5), '00:00');
});

test('копия SDK на стенде совпадает с пакетом', () => {
  const root = new URL('../../', import.meta.url);
  assert.equal(readFileSync(new URL('mobile/public/sdk/sabyr-sdk.js', root), 'utf8'), readFileSync(new URL('sdk/sabyr-sdk.js', root), 'utf8'));
});

test('пример встраивания — не длиннее 20 строк кода', () => {
  const html = readFileSync(new URL('../example/index.html', import.meta.url), 'utf8');
  const script = html.split('<script type="module">')[1].split('</script>')[0];
  const lines = script.split('\n').filter((l) => l.trim() && !l.trim().startsWith('//'));
  assert.ok(lines.length <= 20, `строк кода: ${lines.length}`);
});
