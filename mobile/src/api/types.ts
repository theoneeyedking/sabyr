// Типы ответов API Sabyr (источник истины — backend/intervention/services.py: present_transfer).
export type Lang = 'kz' | 'ru';
export type RiskLevel = 'low' | 'medium' | 'high';
export type TransferStatus = 'allowed' | 'warned' | 'cooldown' | 'confirmed' | 'cancelled' | 'declined';
export type TransferAction = 'allow' | 'warn' | 'cooldown';

export type DemoUser = { id: number; full_name: string; age: number; lang: Lang; bank: string };

export type Client = {
  id: number;
  full_name: string;
  age: number;
  lang: Lang;
  phone: string;
  bank: { code: string; name: string };
  account: { number: string; balance: string } | null;
  trusted_contact: {
    name: string; relation: string; phone: string;
    /** смена или отвязка ждёт 24 часа; до этого действует прежнее доверенное лицо */
    pending?: { action: 'change' | 'remove'; effective_at: string; name: string; phone: string } | null;
  } | null;
  trusted_for: string[];
};

export type Reason = { code: string; text: string; ru?: string; kz?: string; source?: 'llm' | 'partial' | 'template' };
export type Scheme = { code: string; title: string; how: string };
export type Recipient = { account: string; name: string; bank: string };
export type TrustedRequestBrief = {
  id: number;
  status: 'pending' | 'approved' | 'declined' | 'expired';
  trusted_name: string;
  trusted_phone?: string;
  /** До этого времени ждём ответа доверенного лица; потом перевод отменяется. */
  expires_at?: string;
};
export type Blocker = { code: string; message: string; seconds_left?: number };

export type LedgerFlag = {
  reason?: string;
  bank?: string;
  bank_name?: string;
  bank_code?: string;
  flagged_by?: string;
  [key: string]: unknown;
};
export type LedgerInfo = { status: string; flagged: boolean; account_hash?: string; flags: LedgerFlag[] };

export type TransferState = {
  transfer_id: string;
  status: TransferStatus;
  amount: string;
  created_at: string;
  recipient: Recipient;
  risk: {
    score: number;
    level: RiskLevel;
    sender_score: number | null;
    recipient_score: number | null;
    reasons: Reason[];
    scheme: Scheme | null;
  };
  action: TransferAction;
  cooldown_until: string | null;
  cooldown_seconds_left: number;
  trusted_request: TrustedRequestBrief | null;
  assistant_turns: number;
  can_confirm: boolean;
  blockers: Blocker[];
  ledger?: LedgerInfo;
  /** Счёт получателя отмечен в реестре по этому переводу. */
  fraud_reported?: boolean;
};

export type HistoryItem = {
  transfer_id: string;
  direction: 'in' | 'out';
  amount: string;
  status: TransferStatus;
  created_at: string;
  counterparty: { account: string; name: string };
  risk_score: number | null;
  risk_level: RiskLevel | '';
};

export type IncomingRequest = {
  id: number;
  status: 'pending' | 'approved' | 'declined' | 'expired';
  created_at: string;
  responded_at: string | null;
  expires_at?: string;
  transfer: {
    transfer_id: string;
    status: TransferStatus;
    amount: string;
    sender_name: string;
    recipient: Recipient;
    risk_score: number;
    risk_level: RiskLevel;
    reasons: Reason[];
    scheme: Scheme | null;
    signals: { on_call: boolean; screen_share: boolean };
  };
};

export type ChatMessage = { role: 'assistant' | 'user'; text: string; created_at?: string };

export type AssistantResponse = {
  transfer_id: string;
  messages: ChatMessage[];
  reply: ChatMessage | null;
  turn: number;
  max_turns: number;
  done: boolean;
  provider: 'anthropic' | 'own' | 'static' | string;
  degraded: boolean;
  can_confirm: boolean;
};

/** Вход добровольца по QR: свежая демо-сессия. */
export type DemoSessionInfo = { session_id: number; on_call: boolean; recipient: string; role?: 'client' | 'trusted' };
export type DemoJoin = DemoSessionInfo & { token: string; client: Client };
