// Живое демо на сцене: ссылки из QR и адрес WebSocket. Только чистые функции — их проверяют тесты.

/** Что открыто по ссылке: доброволец (/demo/<код>) или ведущий в роли доверенного лица (/demo/<код>/trusted#key=…). */
export type StageLink =
  | { kind: 'join'; code: string }
  | { kind: 'trusted'; code: string; key: string };

/** Роль телефона в демо-сессии. */
export type StageInfo = {
  role: 'client' | 'trusted';
  code: string;
  sessionId: number;
  /** Счёт мошенника этой сессии — подставляется в форму перевода. */
  recipient: string;
  /** Ключ ведущего: нужен телефону в роли доверенного лица, чтобы следить за сменой сессии. */
  key?: string;
};

const CODE = /^[A-Za-z0-9_-]{4,16}$/;

export function parseStageLink(pathname: string, hash = ''): StageLink | null {
  const parts = pathname.split('/').filter(Boolean);
  if (parts[0] !== 'demo' || !parts[1] || !CODE.test(parts[1])) return null;
  if (parts.length === 2) return { kind: 'join', code: parts[1] };
  if (parts.length === 3 && parts[2] === 'trusted') {
    const key = new URLSearchParams(hash.replace(/^#/, '')).get('key') ?? '';
    return key ? { kind: 'trusted', code: parts[1], key } : null;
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

/** Адрес API для веб-сборки на сервере: EXPO_PUBLIC_API_URL=origin — тот же домен, что у страницы. */
export function resolveOrigin(url: string, origin: string | undefined): string {
  return url === 'origin' && origin ? origin.replace(/\/+$/, '') : url;
}
