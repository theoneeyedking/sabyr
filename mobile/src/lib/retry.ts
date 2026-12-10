import { ApiError } from '../api/client';

/** Сколько раз приложение само повторяет запрос проверки перевода и с какой паузой (флаг auto_retry). */
export const RETRY_TIMES = 2;
export const RETRY_PAUSE_MS = 2000;
/** Новая попытка не начинается позже этого срока от нажатия: при зависшей связи человек не ждёт минуту. */
export const RETRY_BUDGET_MS = 25000;

/** Ключ повтора: один на перевод (получатель и сумма), одинаковый во всех повторах и повторных нажатиях. */
export function newRetryKey(): string {
  let out = '';
  while (out.length < 32) out += Math.floor(Math.random() * 0x100000000).toString(16).padStart(8, '0');
  return `${Date.now().toString(36)}-${out.slice(0, 32)}`;
}

// ответ не от сервера стенда, а от туннеля или прокси перед ним: до сервера запрос мог не дойти
const GATEWAY = new Set([502, 503, 504, 520, 521, 522, 523, 524, 530]);

/** Повторять можно только то, что похоже на обрыв связи. Отказ самого сервера (400, 404, 409…) — не повторяем. */
export function isNetworkFailure(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  return e.code === 'network' || (GATEWAY.has(e.status) && e.code === `http_${e.status}`);
}

type Options = {
  times?: number; pauseMs?: number; budgetMs?: number; sleep?: (ms: number) => Promise<void>; now?: () => number;
};

const wait = (ms: number) => new Promise<void>((resolve) => { setTimeout(resolve, ms); });

/** Выполнить запрос; при обрыве связи повторить до `times` раз с паузой. Другие ошибки отдаются сразу. */
export async function withRetry<T>(run: () => Promise<T>, opts: Options = {}): Promise<T> {
  const { times = RETRY_TIMES, pauseMs = RETRY_PAUSE_MS, budgetMs = RETRY_BUDGET_MS, sleep = wait, now = Date.now } = opts;
  const started = now();
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await run();
    } catch (e) {
      if (attempt >= times || !isNetworkFailure(e)) throw e;
      if (now() - started + pauseMs > budgetMs) throw e;   // ждали уже слишком долго — честная ошибка
      await sleep(pauseMs);
    }
  }
}
