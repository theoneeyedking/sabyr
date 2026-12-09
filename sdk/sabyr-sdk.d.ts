export type SabyrLang = 'ru' | 'kz';

/** Сигналы устройства в формате API Sabyr. */
export type SabyrSignals = {
  on_call: boolean;
  screen_share: boolean;
  session_seconds: number;
  recent_call_seconds?: number;
};

export type SabyrReason = { code: string; text: string; rule?: boolean };

/** Состояние перевода — ответ `POST /api/transfers/check` и `GET /api/transfers/<id>`. */
export type SabyrTransfer = {
  transfer_id: string;
  status: 'allowed' | 'warned' | 'cooldown' | 'confirmed' | 'cancelled' | 'declined';
  /** allow — можно исполнять; warn — предупреждение; pause — пауза и доверенное лицо. */
  action: 'allow' | 'warn' | 'pause';
  amount: string;
  recipient: { account: string; name: string; bank: string };
  risk: { score: number; level: 'low' | 'medium' | 'high'; reasons: SabyrReason[] };
  cooldown_seconds_left: number;
  trusted_request: { status: 'pending' | 'approved' | 'declined' | 'expired'; trusted_name: string } | null;
  can_confirm: boolean;
  blockers: string[];
};

export class SabyrError extends Error {
  code: string;
  status: number;
}

export function createSabyr(config: { baseUrl: string; token: string; lang?: SabyrLang; fetch?: typeof fetch }): {
  /** 1. Сигналы устройства: звонок и показ экрана передаёт приложение банка, время в приложении считает SDK. */
  collectSignals(native?: { onCall?: boolean; screenShare?: boolean; recentCallSeconds?: number | null }): SabyrSignals;
  /** 2. Проверка перевода. */
  checkTransfer(input: { recipientAccount: string; amount: number | string; signals?: SabyrSignals }): Promise<SabyrTransfer>;
  /** 3. Экран паузы; исход — подтверждён клиентом или остановлен. */
  showPause(check: SabyrTransfer, options: { container: HTMLElement; pollMs?: number }): Promise<'confirmed' | 'cancelled' | 'replaced'>;
};

export function pauseHtml(state: SabyrTransfer, lang?: SabyrLang): string;
export function formatLeft(seconds: number): string;
