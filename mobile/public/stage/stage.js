// Общее для экрана сцены и пульта: ключ ведущего, адреса API и WebSocket, подписка на состояние сцены.
// Без зависимостей и сборки — страница должна открываться на любом ноутбуке у проектора.

const params = new URLSearchParams(location.search);
const hash = new URLSearchParams(location.hash.replace(/^#/, ''));

/** API на том же домене; ?api=http://localhost:18000 — для стенда без прокси. */
export const API = (params.get('api') || location.origin).replace(/\/+$/, '');
/** WebSocket: ?ws=ws://localhost:8002 — для стенда без прокси, иначе тот же хост, что у API. */
export const WS = (params.get('ws') || API.replace(/^http/, 'ws')).replace(/\/+$/, '');

const KEY_STORE = 'sabyr.stageKey';

function safeGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function safeSet(k, v) { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch { /* приватный режим */ } }

/** Ключ ведущего: из #key=… один раз, дальше из localStorage. В адресной строке не остаётся. */
export function stageKey() {
  const fromUrl = hash.get('key') || params.get('key');
  if (fromUrl) {
    safeSet(KEY_STORE, fromUrl);
    const clean = new URL(location.href);
    clean.hash = '';
    clean.searchParams.delete('key');
    history.replaceState(null, '', clean.toString());
  }
  return safeGet(KEY_STORE) || '';
}

export function forgetKey() { safeSet(KEY_STORE, ''); }
export function rememberKey(k) { safeSet(KEY_STORE, k.trim()); }

export class StageError extends Error {
  constructor(code, message, status) { super(message); this.code = code; this.status = status; }
}

export async function api(key, method, path, body) {
  let res;
  try {
    res = await fetch(API + path, {
      method,
      headers: {
        'X-Stage-Key': key, Accept: 'application/json', 'ngrok-skip-browser-warning': '1',
        ...(body ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new StageError('network', 'Нет связи с сервером', 0);
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const e = data && data.error;
    throw new StageError(e ? e.code : `http_${res.status}`, e ? e.message : `Ошибка ${res.status}`, res.status);
  }
  return data;
}

/**
 * Подписка на состояние сцены: сначала GET, потом WebSocket; при обрыве — переподключение (1→8 с)
 * и опрос раз в 2 с, пока сокет не поднимется. onLive(true|false) — для индикатора связи.
 */
/** onMessage — остальные сообщения сервера (зеркало экрана добровольца); send() шлёт на сервер, если связь открыта. */
// mirror: true — только экран сцены: ему идёт поток зеркала телефона (пульту и телефону ведущего он не нужен)
export function subscribe(key, onState, onLive, onError, onMessage = () => {}, { mirror = false } = {}) {
  let code = null;
  let ws = null;
  let open = false;
  let attempt = 0;
  let stopped = false;

  const pull = async () => {
    try {
      const st = await api(key, 'GET', code ? `/api/stage/${code}` : '/api/stage/current');
      code = st.code;
      onState(st);
      return true;
    } catch (e) {
      onError(e);
      return false;
    }
  };

  const connect = () => {
    if (stopped || !code) return;
    ws = new WebSocket(`${WS}/ws/stage/${encodeURIComponent(code)}`);
    // ключ — первым сообщением, не в адресе (адрес попадает в журналы)
    ws.onopen = () => { ws.send(JSON.stringify(mirror ? { auth: key, mirror: true } : { auth: key })); open = true; attempt = 0; onLive(true); };
    ws.onmessage = (ev) => {
      try {
        const m = JSON.parse(ev.data);
        if (m.type === 'state') onState(m.state);
        else onMessage(m);
      } catch { /* мусор не показываем */ }
    };
    ws.onclose = (ev) => {
      open = false;
      onLive(false);
      if (ev.code === 4403) { onError(new StageError('stage_forbidden', 'Неверный ключ ведущего', 403)); return; }
      if (!stopped) setTimeout(connect, Math.min(8000, 1000 * 2 ** attempt++));
    };
    ws.onerror = () => ws.close();
  };

  (async () => {
    while (!stopped && !(await pull())) await new Promise((r) => setTimeout(r, 2000));
    connect();
  })();
  const poll = setInterval(() => { if (!open && code) pull(); }, 2000);

  return {
    code: () => code,
    send(msg) { if (ws && open && ws.readyState === 1) ws.send(JSON.stringify(msg)); },
    refresh: pull,
    stop() { stopped = true; clearInterval(poll); if (ws) { ws.onclose = null; ws.close(); } },
  };
}

/**
 * Ссылка для добровольца (её кодирует QR): ?app=… в адресе страницы, иначе STAGE_PUBLIC_URL сервера,
 * иначе адрес самой страницы.
 */
export function joinUrl(state) {
  return `${appBase(state)}${state.join_path}`;
}

/** Адрес стенда для телефонов — основа всех ссылок в QR. */
export function appBase(state) {
  return (params.get('app') || state.public_url || location.origin).replace(/\/+$/, '');
}

/** QR ведёт на адрес этой же машины — телефон в зале его не откроет. */
export function joinUrlIsLocal(state) {
  try {
    return ['localhost', '127.0.0.1', '[::1]'].includes(new URL(joinUrl(state)).hostname);
  } catch { return true; }
}

/** QR в SVG (библиотека qrcode-generator, MIT, лежит рядом в lib/). */
export function qrSvg(text, { dark = '#0F1B2A', light = '#FFFFFF' } = {}) {
  const qr = window.qrcode(0, 'M');
  qr.addData(text);
  qr.make();
  const n = qr.getModuleCount();
  const q = 2; // поле вокруг кода
  let path = '';
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (qr.isDark(r, c)) path += `M${c + q} ${r + q}h1v1h-1z`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${n + 2 * q} ${n + 2 * q}" shape-rendering="crispEdges">`
    + `<rect width="100%" height="100%" fill="${light}"/><path d="${path}" fill="${dark}"/></svg>`;
}

export const money = (v) => `${Number(v || 0).toLocaleString('ru-RU', { maximumFractionDigits: 0 })} ₸`;

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (ch) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[ch]));

/** Ответы в реестре человеческим языком. */
export const LEDGER_LABEL = {
  WARNING_SHOWN: 'Показано предупреждение',
  CONFIRMED_AFTER_WARNING: 'Клиент подтвердил после предупреждения',
  CANCELLED_BY_CLIENT: 'Клиент отменил перевод',
  DECLINED_BY_TRUSTED_PERSON: 'Доверенное лицо отклонило',
  APPROVED_BY_TRUSTED_PERSON: 'Доверенное лицо разрешило',
  REPORTED_AS_FRAUD_BY_CLIENT: 'Клиент сообщил о мошенничестве',
  NO_ANSWER_FROM_TRUSTED_PERSON: 'Доверенное лицо не ответило',
};

export const STATUS_LABEL = {
  allowed: 'Перевод проверен, риск низкий',
  warned: 'Показано предупреждение',
  cooldown: 'Пауза перед переводом',
  confirmed: 'Перевод исполнен',
  cancelled: 'Клиент отменил перевод',
  declined: 'Доверенное лицо отклонило перевод',
};

export const TRUSTED_LABEL = {
  pending: 'Ждём ответа',
  approved: 'Разрешило',
  declined: 'Отклонило',
  expired: 'Не ответило вовремя',
};

export const LEVEL_LABEL = { low: 'Низкий', medium: 'Средний', high: 'Высокий' };
