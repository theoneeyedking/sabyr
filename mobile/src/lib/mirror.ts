// Зеркало экрана добровольца для живого демо: только веб-версия, только сессия «на экране» пульта.
// Записываются изменения разметки страницы (библиотека rrweb, MIT), а не видео: экран сцены собирает
// из них живую копию. Скрипт записи подгружается с того же сервера (/stage/lib) только когда нужен,
// поэтому первая загрузка приложения не тяжелеет.

type RrwebEvent = { type: number; timestamp: number; data?: unknown };
type RecordFn = ((opts: Record<string, unknown>) => (() => void) | undefined) & {
  takeFullSnapshot?: (isCheckout?: boolean) => void;
};

const SCRIPT = '/stage/lib/rrweb-record.min.js';
const FLUSH_MS = 150;
const MAX_BATCH = 400;   // сервер принимает до 500 событий в пачке

let loading: Promise<RecordFn | null> | null = null;

/** Загрузить скрипт записи один раз; null — не веб или скрипт недоступен (тогда зеркала просто нет). */
function loadRecorder(): Promise<RecordFn | null> {
  if (typeof document === 'undefined' || typeof window === 'undefined') return Promise.resolve(null);
  const ready = () => (window as unknown as { rrwebRecord?: { record?: RecordFn } }).rrwebRecord?.record ?? null;
  if (ready()) return Promise.resolve(ready());
  loading ??= new Promise((resolve) => {
    const s = document.createElement('script');
    s.src = SCRIPT;
    s.async = true;
    s.onload = () => resolve(ready());
    s.onerror = () => { loading = null; resolve(null); };
    document.head.appendChild(s);
  });
  return loading;
}

/**
 * Запись экрана, пока зеркало включено с пульта. send получает пачки событий; если отправить нельзя
 * (WebSocket закрыт), пачка отбрасывается — после переподключения сервер попросит кадр целиком.
 */
export function createMirror(send: (events: RrwebEvent[]) => boolean) {
  let stop: (() => void) | undefined;
  let record: RecordFn | null = null;
  let buffer: RrwebEvent[] = [];
  let timer: ReturnType<typeof setInterval> | null = null;
  let wanted = false;

  const flush = () => {
    while (buffer.length) {
      const batch = buffer.splice(0, MAX_BATCH);
      if (!send(batch)) {
        buffer = [];
        return;
      }
    }
  };

  return {
    async start() {
      wanted = true;
      if (stop) {
        record?.takeFullSnapshot?.(true);
        return;
      }
      record = await loadRecorder();
      if (!record || !wanted || stop) return;
      stop = record({
        emit: (e: RrwebEvent) => { buffer.push(e); },
        // движение пальца не нужно, прокрутка и ввод — не чаще, чем видно глазу
        sampling: { mousemove: false, mouseInteraction: true, scroll: 150, input: 'last' },
        inlineStylesheet: true,
        recordCanvas: false,
        collectFonts: false,
        maskAllInputs: false,
      });
      timer = setInterval(flush, FLUSH_MS);
    },
    /** Экран сцены переподключился или открылся заново — прислать кадр целиком. */
    snapshot() {
      if (stop) record?.takeFullSnapshot?.(true);
    },
    stop() {
      wanted = false;
      stop?.();
      stop = undefined;
      if (timer) clearInterval(timer);
      timer = null;
      buffer = [];
    },
  };
}
