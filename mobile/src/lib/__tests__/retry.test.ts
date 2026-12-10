import { ApiError, createApi } from '../../api/client';
import { isNetworkFailure, newRetryKey, withRetry } from '../retry';

const network = () => new ApiError('network', 'Нет связи с сервером', 0);
const noSleep = { sleep: () => Promise.resolve() };

describe('повтор проверки перевода (флаг auto_retry)', () => {
  it('ключ подходит серверу и не повторяется', () => {
    const a = newRetryKey();
    expect(a).toMatch(/^[A-Za-z0-9_-]{16,64}$/);
    expect(newRetryKey()).not.toBe(a);
  });

  it('повторяется только обрыв связи', () => {
    expect(isNetworkFailure(network())).toBe(true);
    expect(isNetworkFailure(new ApiError('http_502', '', 502))).toBe(true);
    expect(isNetworkFailure(new ApiError('http_530', '', 530))).toBe(true);
    expect(isNetworkFailure(new ApiError('insufficient_funds', 'Недостаточно средств', 400))).toBe(false);
    expect(isNetworkFailure(new ApiError('check_in_progress', '', 409))).toBe(false);
    expect(isNetworkFailure(new ApiError('http_500', '', 500))).toBe(false);
    expect(isNetworkFailure(new Error('что-то ещё'))).toBe(false);
  });

  it('после обрыва запрос повторяется и возвращает ответ', async () => {
    const pauses: number[] = [];
    const run = jest.fn().mockRejectedValueOnce(network()).mockRejectedValueOnce(network()).mockResolvedValue('ok');
    await expect(withRetry(run, { sleep: async (ms) => { pauses.push(ms); } })).resolves.toBe('ok');
    expect(run).toHaveBeenCalledTimes(3);
    expect(pauses).toEqual([2000, 2000]);
  });

  it('не больше двух повторов: третий обрыв — ошибка клиенту', async () => {
    const run = jest.fn().mockRejectedValue(network());
    await expect(withRetry(run, noSleep)).rejects.toMatchObject({ code: 'network' });
    expect(run).toHaveBeenCalledTimes(3);
  });

  it('зависшая связь: после долгого ожидания новых попыток нет', async () => {
    let clock = 0;
    const run = jest.fn(async () => { clock += 20000; throw network(); });   // каждая попытка — таймаут 20 с
    await expect(withRetry(run, { ...noSleep, now: () => clock })).rejects.toMatchObject({ code: 'network' });
    expect(run).toHaveBeenCalledTimes(2);                                    // 20 с + пауза + 20 с, третьей нет
  });

  it('отказ сервера не повторяется', async () => {
    const run = jest.fn().mockRejectedValue(new ApiError('recipient_not_found', 'Счёт получателя не найден', 404));
    await expect(withRetry(run, noSleep)).rejects.toMatchObject({ code: 'recipient_not_found' });
    expect(run).toHaveBeenCalledTimes(1);
  });

  it('ключ уходит заголовком Idempotency-Key, без ключа заголовка нет', async () => {
    const calls: Record<string, string>[] = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = jest.fn(async (_url: unknown, init?: { headers?: Record<string, string> }) => {
      calls.push(init?.headers ?? {});
      return { ok: true, status: 200, json: async () => ({}) };
    }) as unknown as typeof fetch;
    try {
      const api = createApi({ baseUrl: 'http://stand', token: 't', lang: 'ru' });
      const signals = { on_call: false, screen_share: false, session_seconds: 1 } as never;
      await api.check('KZ00', 100, signals, 'k'.repeat(32));
      await api.check('KZ00', 100, signals);
    } finally {
      globalThis.fetch = realFetch;
    }
    expect(calls[0]['Idempotency-Key']).toBe('k'.repeat(32));
    expect('Idempotency-Key' in calls[1]).toBe(false);
  });
});
