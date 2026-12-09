// Живое демо на сцене: ссылки из QR и адрес WebSocket. Только чистые функции — их проверяют тесты.

/**
 * Что открыто по ссылке: доброволец (/demo/<код>) или телефон ведущего — в роли доверенного лица
 * (/demo/<код>/trusted#key=…) либо владельца счёта-получателя (/demo/<код>/recipient#key=…, флаг recipient_guard).
 */
export type StageLink =
  | { kind: 'join'; code: string }
  | { kind: 'trusted'; code: string; key: string; persona?: 'recipient' };

/** Роль телефона в демо-сессии. */
export type StageInfo = {
  role: 'client' | 'trusted';
  code: string;
  sessionId: number;
  /** Счёт мошенника этой сессии — подставляется в форму перевода. */
  recipient: string;
  /** Ключ ведущего: нужен телефону в роли доверенного лица, чтобы следить за сменой сессии. */
  key?: string;
  /** Телефон ведущего вошёл не доверенным лицом, а владельцем счёта-получателя (E3). */
  persona?: 'recipient';
};

const CODE = /^[A-Za-z0-9_-]{4,16}$/;

/**
 * Значение параметра из строки вида «a=1&b=2» (можно с ведущими ? или #).
 * Свой разбор вместо URLSearchParams: в React Native его get() бросает «not implemented».
 */
export function queryParam(query: string, name: string): string | null {
  for (const part of query.replace(/^[?#]/, '').split('&')) {
    const eq = part.indexOf('=');
    const k = eq < 0 ? part : part.slice(0, eq);
    if (k !== name) continue;
    try {
      return decodeURIComponent((eq < 0 ? '' : part.slice(eq + 1)).replace(/\+/g, ' '));
    } catch {
      return null;
    }
  }
  return null;
}

export function parseStageLink(pathname: string, hash = ''): StageLink | null {
  const parts = pathname.split('/').filter(Boolean);
  if (parts[0] !== 'demo' || !parts[1] || !CODE.test(parts[1])) return null;
  if (parts.length === 2) return { kind: 'join', code: parts[1] };
  if (parts.length === 3 && parts[2] === 'trusted') {
    const key = queryParam(hash, 'key') ?? '';
    return key ? { kind: 'trusted', code: parts[1], key } : null;
  }
  if (parts.length === 3 && parts[2] === 'recipient') {
    const key = queryParam(hash, 'key') ?? '';
    return key ? { kind: 'trusted', code: parts[1], key, persona: 'recipient' } : null;
  }
  return null;
}

/**
 * Адрес WebSocket: EXPO_PUBLIC_WS_URL (например, ws://localhost:8002 на стенде без прокси),
 * иначе тот же хост, что у API (за прокси Caddy путь /ws/ ведёт в процесс ws).
 */
export function wsUrl(apiUrl: string, override: string | undefined, path: string): string {
  const base = (override ?? '').trim() || apiUrl.trim().replace(/^http/, 'ws');
  return base.replace(/\/+$/, '') + path;
}

/** Задержка переподключения: 1, 2, 4 с… но не больше 8 с — на сцене ждать дольше нельзя. */
export function reconnectDelay(attempt: number): number {
  return Math.min(8000, 1000 * 2 ** Math.max(0, attempt));
}

/** Случайный идентификатор телефона: повторное открытие ссылки продолжает ту же демо-сессию. */
export function newDeviceId(random: () => number = Math.random): string {
  let s = '';
  for (let i = 0; i < 24; i++) s += 'abcdefghijklmnopqrstuvwxyz0123456789'[Math.floor(random() * 36)];
  return s;
}

/**
 * Ссылка для приложения (QR «Телефон команды» на пульте): sabyr://demo/<код>?api=<адрес стенда>.
 * api — адрес стенда, чтобы телефон не нужно было настраивать вручную; принимается только http(s).
 */
export function parseAppLink(url: string): { link: StageLink; api: string | null } | null {
  const m = /^sabyr:\/\/([^?#]*)(\?[^#]*)?(#.*)?$/i.exec(url.trim());
  if (!m) return null;
  const link = parseStageLink(`/${m[1]}`, m[3] ?? '');
  if (!link) return null;
  const api = queryParam(m[2] ?? '', 'api');
  return { link, api: api && /^https?:\/\/[^\s/]+/i.test(api) ? api.replace(/\/+$/, '') : null };
}

/** Код сцены, введённый в демо-меню руками (или вставленная ссылка на /demo/<код>). */
export function parseStageCode(input: string): string | null {
  const s = input.trim();
  const fromUrl = /\/demo\/([^/?#\s]+)/.exec(s);
  const code = fromUrl ? fromUrl[1] : s;
  return CODE.test(code) ? code : null;
}

/** Адрес API для веб-сборки на сервере: EXPO_PUBLIC_API_URL=origin — тот же домен, что у страницы. */
export function resolveOrigin(url: string, origin: string | undefined): string {
  return url === 'origin' && origin ? origin.replace(/\/+$/, '') : url;
}
