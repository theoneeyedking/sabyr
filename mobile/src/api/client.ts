import type {
  AssistantResponse, Client, DemoJoin, DemoSessionInfo, DemoUser, HistoryItem, IncomingRequest, Lang, TransferState,
} from './types';
import type { TransferSignals } from '../lib/signals';

/** Ошибка API: код из `{"error": {"code", "message"}}` либо network / http_<статус>. */
export class ApiError extends Error {
  code: string;
  status: number;
  extra: Record<string, unknown>;

  constructor(code: string, message: string, status: number, extra: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.extra = extra;
  }
}

export type ApiConfig = { baseUrl: string; token: string | null; lang: Lang };

/** Заголовок Accept-Language: сервер понимает kk и ru. */
export function acceptLanguage(lang: Lang): string {
  return lang === 'kz' ? 'kk' : 'ru';
}

export function joinUrl(baseUrl: string, path: string): string {
  return baseUrl.trim().replace(/\/+$/, '') + path;
}

const TIMEOUT_MS = 20000;

async function request<T>(cfg: ApiConfig, method: string, path: string, body?: unknown,
  extraHeaders: Record<string, string> = {}): Promise<T> {
  const headers: Record<string, string> = {
    ...extraHeaders,
    Accept: 'application/json',
    'Accept-Language': acceptLanguage(cfg.lang),
    // бесплатный туннель ngrok без этого заголовка отдаёт браузеру страницу-предупреждение вместо ответа API
    'ngrok-skip-browser-warning': '1',
  };
  if (cfg.token) headers.Authorization = `Token ${cfg.token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(joinUrl(cfg.baseUrl, path), {
      method, headers, signal: controller.signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError('network', 'Нет связи с сервером', 0);
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 204) return undefined as T;
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    data = null; // не JSON (например, HTML-страница 404/500)
  }
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string } } | null)?.error;
    if (err && typeof err === 'object') {
      const { code, message, ...extra } = err as Record<string, unknown>;
      throw new ApiError(String(code ?? `http_${res.status}`), String(message ?? ''), res.status, extra);
    }
    const detail = (data as { detail?: string } | null)?.detail;
    throw new ApiError(res.status === 401 ? 'unauthorized' : `http_${res.status}`, String(detail ?? ''), res.status);
  }
  return data as T;
}

/** Все вызовы API Sabyr, привязанные к текущим адресу, токену и языку. */
export function createApi(cfg: ApiConfig) {
  return {
    demoUsers: () => request<{ users: DemoUser[] }>(cfg, 'GET', '/api/auth/demo-users').then((r) => r.users),
    login: (clientId: number) =>
      request<{ token: string; client: Client }>(cfg, 'POST', '/api/auth/login', { client_id: clientId }),
    me: () => request<Client>(cfg, 'GET', '/api/me'),
    setLang: (lang: Lang) => request<Client>(cfg, 'PATCH', '/api/me', { lang }),
    history: (limit = 30) =>
      request<{ items: HistoryItem[] }>(cfg, 'GET', `/api/transfers/history?limit=${limit}`).then((r) => r.items),
    /** `retryKey` (флаг auto_retry): по этому ключу сервер на повтор отдаёт тот же перевод, а не создаёт второй. */
    check: (recipientAccount: string, amount: number, signals: TransferSignals, retryKey?: string) =>
      request<TransferState>(cfg, 'POST', '/api/transfers/check', {
        recipient_account: recipientAccount, amount: String(amount), signals,
      }, retryKey ? { 'Idempotency-Key': retryKey } : {}),
    transfer: (id: string) => request<TransferState>(cfg, 'GET', `/api/transfers/${id}`),
    confirm: (id: string, decision: 'confirm' | 'cancel', onCall = false) =>
      request<TransferState>(cfg, 'POST', '/api/transfers/confirm', { transfer_id: id, decision, on_call: onCall }),
    reportFraud: (id: string) =>
      request<TransferState>(cfg, 'POST', '/api/transfers/report', { transfer_id: id }),
    incoming: () => request<{ items: IncomingRequest[] }>(cfg, 'GET', '/api/trusted/incoming').then((r) => r.items),
    respond: (requestId: number, decision: 'approve' | 'decline') =>
      request<IncomingRequest>(cfg, 'POST', '/api/trusted/respond', { request_id: requestId, decision }),
    setContact: (phone: string, relation: string) =>
      request<{ contact: Client['trusted_contact'] }>(cfg, 'PUT', '/api/trusted/contact', { phone, relation }),
    removeContact: () => request<void>(cfg, 'DELETE', '/api/trusted/contact'),
    cancelContactChange: () => request<void>(cfg, 'DELETE', '/api/trusted/contact?cancel=1'),
    askTrusted: (transferId: string) =>
      request<IncomingRequest>(cfg, 'POST', '/api/trusted/request', { transfer_id: transferId }),
    /** Флаги новых функций (включаются на пульте); на стенде без флагов — 404, всё выключено. */
    flags: () => request<{ flags: Record<string, boolean> }>(cfg, 'GET', '/api/flags'),
    /** Звонит ли клиенту банк прямо сейчас — ответ колл-центра (флаг call_banner). */
    callCenterStatus: () =>
      request<{ bank_calling: boolean; source: 'stage_control' | 'not_connected' }>(cfg, 'GET', '/api/callcenter/status'),
    /** «Что вам скажут дальше» — шаги схемы и следующая фраза мошенника (флаг next_steps). */
    nextSteps: (transferId: string) => request<NextSteps>(cfg, 'GET', `/api/transfers/${encodeURIComponent(transferId)}/next-steps`),
    /** Сценарий демо-сессии, выбранный с пульта (флаг fake_shop). */
    scenario: () => request<{ kind: 'fake_shop' | null; amount?: string; recipient?: string }>(cfg, 'GET', '/api/scenario'),
    // живое демо на сцене
    joinDemo: (code: string, deviceId: string) =>
      request<DemoJoin>(cfg, 'POST', `/api/demo/${encodeURIComponent(code)}/join`, { device_id: deviceId }),
    demoSession: () => request<DemoSessionInfo>(cfg, 'GET', '/api/demo/session'),
    /** Телефон сам сообщает стенду о настоящем звонке (нативный модуль Android). */
    demoSignals: (onCall: boolean) =>
      request<DemoSessionInfo & { device_call: boolean }>(cfg, 'POST', '/api/demo/signals', { on_call: onCall }),
    stageTrustedLogin: (code: string, key: string) =>
      request<{ token: string; client: Client; session_id: number }>(
        cfg, 'GET', `/api/stage/${encodeURIComponent(code)}/trusted-login`, undefined, { 'X-Stage-Key': key }),
    /** Телефон ведущего входит владельцем счёта-получателя выбранной сессии (флаг recipient_guard). */
    stageRecipientLogin: (code: string, key: string) =>
      request<{ token: string; client: Client; session_id: number }>(
        cfg, 'GET', `/api/stage/${encodeURIComponent(code)}/recipient-login`, undefined, { 'X-Stage-Key': key }),
    /** «Сейф» (флаг safe): сумма, которую нельзя перевести без паузы 24 часа и доверенного лица. */
    safe: () => request<SafeState>(cfg, 'GET', '/api/safe'),
    safeSet: (amount: number) => request<SafeState>(cfg, 'PUT', '/api/safe', { amount: String(amount) }),
    safeCancel: () => request<SafeState>(cfg, 'DELETE', '/api/safe'),
    /** Ссылки на озвучку реплик помощника (флаг assistant_voice); `available: false` — сервиса речи нет. */
    voiceLinks: (transferId: string) =>
      request<{ available: boolean; items: { n: number; url: string }[] }>(
        cfg, 'GET', `/api/transfers/${encodeURIComponent(transferId)}/speech`),
    /** «Меня обманули»: сообщить о состоявшемся переводе (флаг report_scam). Повтор возвращает ту же запись. */
    scamReport: (transferId: string) =>
      request<ScamReport>(cfg, 'POST', `/api/transfers/${encodeURIComponent(transferId)}/scammed`),
    /** Отправленные сообщения и переводы, о которых ещё можно сообщить (решает сервер). */
    scamReports: () => request<{ items: ScamReport[]; available: string[] }>(cfg, 'GET', '/api/scam-reports'),
    /** Sabyr для получателя: похож ли мой счёт на транзитный (флаг recipient_guard). */
    recipientGuard: () => request<RecipientGuard>(cfg, 'GET', '/api/recipient-guard'),
    recipientGuardReport: () => request<RecipientGuard>(cfg, 'POST', '/api/recipient-guard/report'),
    assistant: (transferId: string, text?: string) =>
      request<AssistantResponse>(cfg, 'POST', '/api/assistant/message',
        text ? { transfer_id: transferId, text } : { transfer_id: transferId }),
  };
}

export type Api = ReturnType<typeof createApi>;

/** «Сейф»: действующая сумма и отложенное уменьшение (вступает в силу через сутки). */
export type SafeState = {
  amount: string | null;
  pending: { amount: string; effective_at: string } | null;
  balance: string | null;
  pause_hours: number;
  change_hours: number;
};

/** Сообщение «Меня обманули»: когда отправлено и ссылка на черновик заявления (живёт 15 минут). */
export type ScamReport = { transfer_id: string; reported_at: string; statement_url: string; account_marked?: boolean };

/** Предупреждение владельцу счёта, похожего на транзитный (правила, без языковой модели). */
export type RecipientGuard = {
  show: boolean;
  signs?: { code: string; text: string }[];
  incoming_24h?: number;
  senders?: number;
  reported_at?: string | null;
};

/** Подсказка «Что вам скажут дальше» (шаблон, без языковой модели). */
export type NextSteps = {
  scheme: string;
  scheme_title: string;
  step: number;
  total: number;
  steps: { n: number; text: string; state: 'done' | 'now' | 'next' }[];
  next_phrase: string;
  source: 'template';
};
