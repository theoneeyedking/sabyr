/**
 * Sabyr SDK — три функции, чтобы встроить паузу Sabyr в чужое банковское приложение (веб или WebView).
 *
 *   const sabyr = createSabyr({ baseUrl, token, lang });
 *   const signals = sabyr.collectSignals({ onCall });          // 1. сигналы устройства
 *   const check = await sabyr.checkTransfer({ recipientAccount, amount, signals });   // 2. проверка перевода
 *   const outcome = await sabyr.showPause(check, { container });                      // 3. экран паузы
 *
 * Без зависимостей, один файл. Деньги SDK не двигает: исполнение перевода остаётся за банком —
 * `showPause` только сообщает, чем кончилась пауза («confirmed» или «cancelled»).
 */

const TEXT = {
  ru: {
    title: { warn: 'Проверьте перевод', pause: 'Перевод на паузе' },
    risk: 'Риск', why: 'Почему Sabyr остановил перевод', to: 'Получатель',
    timer: 'До конца паузы', trusted: 'Доверенное лицо',
    trustedState: { pending: 'ждём ответа', approved: 'разрешил(а) перевод', declined: 'отклонил(а) перевод', expired: 'не ответил(а) — перевод отменён' },
    cancel: 'Отменить перевод', confirm: 'Всё равно перевести', stopped: 'Перевод остановлен. Деньги остались на счёте.',
    blocked: 'Подтвердить пока нельзя', rule: 'правило',
  },
  kz: {
    title: { warn: 'Аударымды тексеріңіз', pause: 'Аударым үзілісте' },
    risk: 'Тәуекел', why: 'Sabyr аударымды неге тоқтатты', to: 'Алушы',
    timer: 'Үзілістің соңына дейін', trusted: 'Сенімді тұлға',
    trustedState: { pending: 'жауап күтудеміз', approved: 'аударымға рұқсат берді', declined: 'аударымды қабылдамады', expired: 'жауап бермеді — аударым тоқтатылды' },
    cancel: 'Аударымнан бас тарту', confirm: 'Бәрібір аудару', stopped: 'Аударым тоқтатылды. Ақша шотта қалды.',
    blocked: 'Әзірге растауға болмайды', rule: 'ереже',
  },
};

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = (v) => `${Math.round(Number(v)).toLocaleString('ru-RU').replace(/ /g, ' ')} ₸`;

/** «23:59:10» или «14:05» из секунд. */
export function formatLeft(seconds) {
  const s = Math.max(0, Math.ceil(Number.isFinite(seconds) ? seconds : 0));
  const pad = (n) => String(n).padStart(2, '0');
  const h = Math.floor(s / 3600);
  return h > 0 ? `${h}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}` : `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}

/** Ошибка сервера Sabyr: `code` из `{"error": {"code", "message"}}` либо `network` / `http_<статус>`. */
export class SabyrError extends Error {
  constructor(code, message, status) {
    super(message || code);
    this.name = 'SabyrError';
    this.code = code;
    this.status = status;
  }
}

/** Разметка экрана паузы — чистая функция от состояния перевода (её проверяют тесты). */
export function pauseHtml(state, lang = 'ru') {
  const t = TEXT[lang] || TEXT.ru;
  const final = ['cancelled', 'declined', 'confirmed'].includes(state.status);
  const stopped = state.status === 'cancelled' || state.status === 'declined';
  const req = state.trusted_request;
  const reasons = (state.risk?.reasons || []).map((r) =>
    `<li>${esc(r.text)}${r.rule ? ` <small>${t.rule}</small>` : ''}</li>`).join('');
  return `<div class="sabyr sabyr-${esc(state.risk?.level || 'low')}" data-status="${esc(state.status)}">
    <h2>${t.title[state.action === 'warn' ? 'warn' : 'pause']}</h2>
    <p class="sabyr-sum">${money(state.amount)} → ${esc(state.recipient?.name || '')}</p>
    <p class="sabyr-risk">${t.risk}: <b>${Number(state.risk?.score ?? 0)}</b> / 100</p>
    <h3>${t.why}</h3><ul class="sabyr-reasons">${reasons}</ul>
    ${state.cooldown_seconds_left > 0 && !final ? `<p class="sabyr-timer">${t.timer}: <b data-sabyr="left">${formatLeft(state.cooldown_seconds_left)}</b></p>` : ''}
    ${req ? `<p class="sabyr-trusted">${t.trusted}: ${esc(req.trusted_name)} — ${t.trustedState[req.status] || esc(req.status)}</p>` : ''}
    ${stopped ? `<p class="sabyr-done">${t.stopped}</p>` : ''}
    ${final ? '' : `<div class="sabyr-actions">
      <button type="button" data-sabyr="cancel">${t.cancel}</button>
      <button type="button" data-sabyr="confirm"${state.can_confirm ? '' : ` disabled title="${t.blocked}"`}>${t.confirm}</button>
    </div>`}
  </div>`;
}

const CSS = `.sabyr{font:16px/1.45 system-ui,sans-serif;color:#14181F;background:#fff;border-radius:20px;padding:20px;box-shadow:0 8px 30px rgba(20,24,31,.12);max-width:440px}
.sabyr h2{margin:0 0 6px;font-size:22px}.sabyr h3{margin:14px 0 6px;font-size:15px;color:#5A606A}
.sabyr-high{border-top:6px solid #A4461C}.sabyr-medium{border-top:6px solid #E2A52B}
.sabyr-sum{font-size:20px;font-weight:700;margin:0}.sabyr-risk b{font-size:20px}
.sabyr-reasons{margin:0;padding-left:20px}.sabyr-reasons small{color:#5A606A;border:1px solid #D2D6DC;border-radius:8px;padding:0 6px}
.sabyr-timer b{font-variant-numeric:tabular-nums}.sabyr-done{font-weight:700;color:#0E7C66}
.sabyr-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}
.sabyr button{font:inherit;font-weight:600;min-height:48px;padding:0 18px;border-radius:14px;border:0;cursor:pointer}
.sabyr [data-sabyr=cancel]{background:#14365C;color:#fff}.sabyr [data-sabyr=confirm]{background:#EEF1F5;color:#14181F}
.sabyr button:disabled{opacity:.45;cursor:not-allowed}`;

/**
 * @param {{ baseUrl: string, token: string, lang?: 'ru'|'kz', fetch?: typeof fetch }} config
 *   token — токен клиента банка (как банк его получает — его дело; на стенде это токен демо-сессии).
 */
export function createSabyr(config) {
  const lang = config.lang === 'kz' ? 'kz' : 'ru';
  const doFetch = config.fetch || globalThis.fetch.bind(globalThis);
  const started = Date.now();

  async function call(method, path, body) {
    let res;
    try {
      res = await doFetch(config.baseUrl.replace(/\/+$/, '') + path, {
        method,
        headers: {
          Accept: 'application/json', 'Accept-Language': lang === 'kz' ? 'kk' : 'ru',
          Authorization: `Token ${config.token}`, ...(body ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw new SabyrError('network', 'Нет связи с сервером Sabyr', 0);
    }
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new SabyrError(data?.error?.code || `http_${res.status}`, data?.error?.message || '', res.status);
    return data;
  }

  /**
   * 1. Сигналы устройства в формате API. Браузер сам не знает о звонке и показе экрана — их передаёт
   * приложение банка из своего нативного слоя (`onCall`, `screenShare`); время в приложении SDK считает сам.
   */
  function collectSignals({ onCall = false, screenShare = false, recentCallSeconds = null } = {}) {
    const signals = { on_call: !!onCall, screen_share: !!screenShare, session_seconds: Math.round((Date.now() - started) / 1000) };
    if (recentCallSeconds != null && !onCall) signals.recent_call_seconds = recentCallSeconds;
    return signals;
  }

  /** 2. Проверка перевода: action = allow (можно исполнять), warn (предупреждение) или pause (пауза). */
  function checkTransfer({ recipientAccount, amount, signals }) {
    return call('POST', '/api/transfers/check', {
      recipient_account: recipientAccount, amount: String(amount), signals: signals || collectSignals(),
    });
  }

  /**
   * 3. Экран паузы в `container`. Сам следит за ответом доверенного лица и таймером.
   * Возвращает Promise с исходом: 'confirmed' — клиент подтвердил, банк исполняет перевод; 'cancelled' — перевод остановлен;
   * 'replaced' — в том же контейнере открыли экран другого перевода. Сервер не ответил 5 раз подряд — SabyrError.
   */
  const MAX_FAILS = 5;

  function showPause(check, { container, pollMs = 3000 } = {}) {
    if (check.action === 'allow') return Promise.resolve('confirmed');
    if (!document.getElementById('sabyr-sdk-css')) {
      const style = Object.assign(document.createElement('style'), { id: 'sabyr-sdk-css', textContent: CSS });
      document.head.appendChild(style);
    }
    container.sabyrStop?.();   // прежний экран в этом контейнере останавливаем: иначе два опроса рисуют по очереди
    return new Promise((resolve, reject) => {
      let state = check;
      let fails = 0;
      let until = Date.now() + (state.cooldown_seconds_left || 0) * 1000;
      const draw = () => { container.innerHTML = pauseHtml(state, lang); };
      const stop = () => { clearInterval(poll); clearInterval(tick); container.onclick = null; container.sabyrStop = null; };
      const finish = (outcome) => { stop(); resolve(outcome); };
      // сервер не отвечает несколько раз подряд — не ждём вечно: банк получает ошибку и решает сам
      const failed = (err) => { if (++fails >= MAX_FAILS) { stop(); reject(err); } };
      container.sabyrStop = () => { stop(); resolve('replaced'); };
      const apply = (next) => {
        state = next;
        fails = 0;
        until = Date.now() + (state.cooldown_seconds_left || 0) * 1000;
        draw();
        if (state.status === 'confirmed') finish('confirmed');
        else if (state.status === 'cancelled' || state.status === 'declined') finish('cancelled');
      };
      const act = (decision) => call('POST', '/api/transfers/confirm',
        decision ? { transfer_id: state.transfer_id, decision } : { transfer_id: state.transfer_id }).then(apply).catch(failed);
      container.onclick = (e) => {
        const what = e.target.closest?.('[data-sabyr]')?.dataset.sabyr;
        if (what === 'cancel') act('cancel');
        if (what === 'confirm') act();
      };
      const poll = setInterval(() => call('GET', `/api/transfers/${state.transfer_id}`).then(apply).catch(failed), pollMs);
      const tick = setInterval(() => {
        const el = container.querySelector('[data-sabyr="left"]');
        if (el) el.textContent = formatLeft((until - Date.now()) / 1000);
      }, 1000);
      draw();
    });
  }

  return { collectSignals, checkTransfer, showPause };
}
