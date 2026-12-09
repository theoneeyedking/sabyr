import AsyncStorage from '@react-native-async-storage/async-storage';
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { AppState, Linking, PermissionsAndroid, Platform } from 'react-native';

import * as SabyrSignals from '../../modules/sabyr-signals';
import type { DeviceSignals } from '../../modules/sabyr-signals';
import { ApiError, createApi, type Api } from '../api/client';
import type { Client, Lang } from '../api/types';
import { errorText, translate, type Translate } from '../i18n';
import { defaultApiUrl } from '../lib/config';
import { createMirror } from '../lib/mirror';
import { mergeSignals, sessionSeconds, type DemoToggles, type TransferSignals } from '../lib/signals';
import {
  newDeviceId, parseAppLink, parseStageLink, reconnectDelay, resolveOrigin, wsUrl, type StageInfo, type StageLink,
} from '../lib/stage';

const KEYS = { apiUrl: 'sabyr.apiUrl', token: 'sabyr.token', lang: 'sabyr.lang', stage: 'sabyr.stage', device: 'sabyr.device',
  stageAt: 'sabyr.stageAt' };
/** Сколько телефон после входа по QR сцены считается телефоном зрителя: список героев на входе ему не показываем. */
const STAGE_DEVICE_MS = 12 * 60 * 60 * 1000;

const webOrigin = Platform.OS === 'web' && typeof window !== 'undefined' ? window.location.origin : undefined;
export const DEFAULT_API_URL = resolveOrigin(defaultApiUrl(Platform.OS, process.env.EXPO_PUBLIC_API_URL), webOrigin);
const WS_OVERRIDE = process.env.EXPO_PUBLIC_WS_URL;

type AppContextValue = {
  ready: boolean;
  api: Api;
  apiUrl: string;
  setApiUrl: (url: string) => void;
  token: string | null;
  client: Client | null;
  setClient: (c: Client) => void;
  login: (clientId: number) => Promise<void>;
  logout: () => void;
  refreshMe: () => Promise<void>;
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: Translate;
  /** Текст ошибки для показа; при 401 заодно завершает сессию. */
  describeError: (e: unknown) => string;
  demo: DemoToggles;
  setDemo: (d: DemoToggles) => void;
  device: DeviceSignals;
  refreshDevice: () => void;
  /** Сигналы, которые уйдут в /api/transfers/check прямо сейчас. */
  currentSignals: () => TransferSignals;
  /** Счёт, выбранный в демо-меню для подстановки в форму перевода. */
  prefillAccount: string | null;
  setPrefillAccount: (a: string | null) => void;
  /** Живое демо: роль телефона в демо-сессии (null — обычный режим). */
  stage: StageInfo | null;
  /** Ведущий сбросил демо — показываем «отсканируйте QR ещё раз». */
  stageEnded: boolean;
  /** Код ошибки входа по ссылке демо (stage_not_found, stage_full, network…). */
  stageError: string | null;
  /** Снять отметку «телефон зрителя»: снова показать список демо-пользователей (демо-меню). */
  leaveStageDevice: () => void;
  /** Растёт при событии «изменилось» с сервера — экраны могут обновиться сразу, не дожидаясь опроса. */
  stageTick: number;
  /** Войти в живое демо по коду сцены (телефон команды с приложением). false — не вышло, причина в stageError. */
  joinStage: (code: string) => Promise<boolean>;
  /** Флаги новых функций с сервера: нет ключа или сервер старый — функция выключена. */
  flags: Record<string, boolean>;
};

const Ctx = createContext<AppContextValue | null>(null);

export function useApp(): AppContextValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('useApp вне AppProvider');
  return v;
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const [apiUrl, setApiUrlState] = useState(DEFAULT_API_URL);
  const [token, setToken] = useState<string | null>(null);
  const [client, setClient] = useState<Client | null>(null);
  const [lang, setLangState] = useState<Lang>('kz');
  const [demo, setDemo] = useState<DemoToggles>({ onCall: false, screenShare: false });
  const [device, setDevice] = useState<DeviceSignals>(() => SabyrSignals.getSignals());
  const [prefillAccount, setPrefillAccount] = useState<string | null>(null);
  const [stage, setStage] = useState<StageInfo | null>(null);
  const [stageEnded, setStageEnded] = useState(false);
  const [stageError, setStageError] = useState<string | null>(null);
  const [stageTick, setStageTick] = useState(0);
  const [flags, setFlags] = useState<Record<string, boolean>>({});
  const flagsSeq = useRef(0);
  const sessionStart = useRef(Date.now());
  const wasOnCall = useRef(false);
  const callEndedAt = useRef<number | null>(null);

  const api = useMemo(() => createApi({ baseUrl: apiUrl, token, lang }), [apiUrl, token, lang]);

  const saveStage = (info: StageInfo | null) => {
    setStage(info);
    void (info ? AsyncStorage.setItem(KEYS.stage, JSON.stringify(info)) : AsyncStorage.removeItem(KEYS.stage))
      .catch(() => {});
  };

  /** Вход по ссылке из QR: доброволец получает свежую демо-сессию, ведущий — доверенное лицо текущей сессии. */
  async function enterStage(link: StageLink, base: string, uiLang: Lang): Promise<boolean> {
    const anon = createApi({ baseUrl: base, token: null, lang: uiLang });
    // Запоминаем, что это телефон зрителя: после сброса демо или обновления страницы он не увидит на входе
    // исходных героев (вход под ними менял бы данные, которые наследуют копии сессий)
    void AsyncStorage.setItem(KEYS.stageAt, String(Date.now())).catch(() => {});
    try {
      if (link.kind === 'join') {
        let device = await AsyncStorage.getItem(KEYS.device).catch(() => null);
        if (!device) {
          device = newDeviceId();
          void AsyncStorage.setItem(KEYS.device, device).catch(() => {});
        }
        const res = await anon.joinDemo(link.code, device);
        sessionStart.current = Date.now();
        setToken(res.token);
        setClient(res.client);
        setLangState(res.client.lang);
        setDemo({ onCall: res.on_call, screenShare: false });
        saveStage({ role: 'client', code: link.code, sessionId: res.session_id, recipient: res.recipient });
        void AsyncStorage.multiSet([[KEYS.token, res.token], [KEYS.lang, res.client.lang]]).catch(() => {});
        // Телефон команды с приложением: без разрешения «Телефон» модуль не узнает о настоящем звонке
        if (Platform.OS === 'android') {
          void PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.READ_PHONE_STATE)
            .catch(() => null).then(() => setDevice(SabyrSignals.getSignals()));
        }
      } else {
        saveStage({ role: 'trusted', code: link.code, key: link.key, sessionId: 0, recipient: '', persona: link.persona });
        await switchTrusted(link.code, link.key, base, uiLang, link.persona);
      }
      return true;
    } catch (e) {
      setStageError(e instanceof ApiError ? e.code : 'unknown');
      return false;
    }
  }

  /** Телефон ведущего: войти доверенным лицом выбранной на пульте сессии (или ждать, если её нет). */
  async function switchTrusted(code: string, key: string, base: string, uiLang: Lang, persona?: 'recipient'): Promise<void> {
    try {
      const anon = createApi({ baseUrl: base, token: null, lang: uiLang });
      // E3: тот же телефон ведущего может войти владельцем счёта-получателя вместо доверенного лица
      const res = await (persona === 'recipient' ? anon.stageRecipientLogin(code, key) : anon.stageTrustedLogin(code, key));
      setToken(res.token);
      setClient(res.client);
      saveStage({ role: 'trusted', code, key, sessionId: res.session_id, recipient: '', persona });
      void AsyncStorage.setItem(KEYS.token, res.token).catch(() => {});
    } catch (e) {
      if (e instanceof ApiError && e.code === 'no_session') {
        setToken(null);
        setClient(null);
        saveStage({ role: 'trusted', code, key, sessionId: 0, recipient: '', persona });
        return;
      }
      throw e;
    }
  }

  // Восстановление сохранённых настроек и сессии.
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [[, url], [, tok], [, lng]] = await AsyncStorage.multiGet([KEYS.apiUrl, KEYS.token, KEYS.lang]);
        if (!alive) return;
        const base = url || DEFAULT_API_URL;
        if (url) setApiUrlState(url);
        const savedLang: Lang | null = lng === 'kz' || lng === 'ru' ? lng : null;
        if (savedLang) setLangState(savedLang);
        // Ссылка из QR живого демо важнее сохранённой сессии
        const link = Platform.OS === 'web' && typeof window !== 'undefined'
          ? parseStageLink(window.location.pathname, window.location.hash) : null;
        if (link) {
          window.history.replaceState(null, '', '/');   // ключ ведущего не остаётся в адресной строке
          await enterStage(link, base, savedLang ?? 'ru');
          return;
        }
        // Приложение открыто ссылкой sabyr://demo/<код> из QR на пульте
        const appLink = Platform.OS !== 'web' ? parseAppLink((await Linking.getInitialURL().catch(() => null)) ?? '') : null;
        if (appLink) {
          const appBase = appLink.api ?? base;
          if (appLink.api) setApiUrl(appLink.api);
          await enterStage(appLink.link, appBase, savedLang ?? 'ru');
          return;
        }
        const [[, savedStage], [, stageAt]] = await AsyncStorage.multiGet([KEYS.stage, KEYS.stageAt]);
        const stageDevice = !!stageAt && Date.now() - Number(stageAt) < STAGE_DEVICE_MS;
        if (tok) {
          try {
            const me = await createApi({ baseUrl: base, token: tok, lang: savedLang ?? 'kz' }).me();
            if (!alive) return;
            setToken(tok);
            setClient(me);
            if (!savedLang) setLangState(me.lang);
            if (savedStage) setStage(JSON.parse(savedStage) as StageInfo);
          } catch {
            await AsyncStorage.removeItem(KEYS.token); // токен устарел или сервер другой
            if (savedStage) {
              // копии демо-сессии удалены сбросом, пока страница была закрыта
              await AsyncStorage.removeItem(KEYS.stage);
              setStageEnded(true);
            } else if (stageDevice) {
              setStageEnded(true);
            }
          }
        } else if (savedStage) {
          const st = JSON.parse(savedStage) as StageInfo;
          if (st.role === 'trusted') setStage(st);   // ведущий ждёт, пока доброволец войдёт по QR
          else if (stageDevice) setStageEnded(true);
        } else if (stageDevice) {
          setStageEnded(true);   // демо сбросили, а зритель обновил страницу
        }
      } catch {
        // хранилище недоступно — работаем с настройками по умолчанию
      } finally {
        if (alive) setReady(true);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Сигналы устройства: подписка на нативный модуль (на web/iOS — ничего не делает).
  const refreshDevice = useCallback(() => setDevice(SabyrSignals.getSignals()), []);
  useEffect(() => SabyrSignals.addSignalsListener(setDevice), []);

  // Сессия отсчитывается от входа или от возврата в приложение.
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') {
        sessionStart.current = Date.now();
        refreshDevice();
      }
    });
    return () => sub.remove();
  }, [refreshDevice]);

  const setApiUrl = useCallback((url: string) => {
    const clean = url.trim().replace(/\/+$/, '') || DEFAULT_API_URL;
    setApiUrlState(clean);
    void AsyncStorage.setItem(KEYS.apiUrl, clean).catch(() => {});
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setClient(null);
    setDemo({ onCall: false, screenShare: false });
    // сброс переключателя «звонок» при выходе — не «конец звонка»: следующий вход не наследует его
    wasOnCall.current = false;
    callEndedAt.current = null;
    setPrefillAccount(null);
    setStage(null);
    void AsyncStorage.multiRemove([KEYS.token, KEYS.stage]).catch(() => {});
  }, []);

  /** Ведущий сбросил демо: сессия добровольца закончилась. */
  const endStage = useCallback(() => {
    logout();
    setStageEnded(true);
  }, [logout]);

  // Живое демо: события с сервера по WebSocket, при обрыве — переподключение и опрос.
  const stageRole = stage?.role;
  const stagePersona = stage?.persona;
  const stageCode = stage?.code;
  const stageKey = stage?.key;
  const stageSessionId = stage?.sessionId ?? 0;
  useEffect(() => {
    if (!stageRole || !stageCode) return;
    if (stageRole === 'client' && !token) return;
    let alive = true;
    let ws: WebSocket | null = null;
    let open = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const path = stageRole === 'client' ? '/ws/demo' : `/ws/stage/${encodeURIComponent(stageCode)}`;
    // токен или ключ ведущего — первым сообщением, не в адресе (адрес попадает в журналы прокси и сервера)
    const secret = stageRole === 'client' ? token ?? '' : stageKey ?? '';
    // Зеркало экрана добровольца на экран сцены: только веб, включает и выключает сервер (сессия «на экране»)
    const mirror = stageRole === 'client' && Platform.OS === 'web'
      ? createMirror((events) => {
        if (!ws || !open || ws.readyState !== 1) return false;
        ws.send(JSON.stringify({ type: 'mirror', events }));
        return true;
      })
      : null;

    const onTrustedState = (pinnedId: number | null) => {
      if (pinnedId === null) {
        if (stageSessionId !== 0) void switchTrusted(stageCode, stageKey ?? '', apiUrl, lang, stagePersona).catch(() => {});
      } else if (pinnedId !== stageSessionId) {
        void switchTrusted(stageCode, stageKey ?? '', apiUrl, lang, stagePersona).catch(() => {});
      } else {
        setStageTick((x) => x + 1);
      }
    };

    const onMessage = (raw: string) => {
      let m: { type?: string; on?: boolean; on_call?: boolean; flags?: Record<string, boolean>;
        state?: { pinned?: { id: number } | null } };
      try {
        m = JSON.parse(raw);
      } catch {
        return;
      }
      if (m.type === 'signals') setDemo((d) => ({ ...d, onCall: !!m.on_call }));
      else if (m.type === 'changed') setStageTick((x) => x + 1);
      else if (m.type === 'ended') endStage();
      else if (m.type === 'flags' && m.flags) {
        flagsSeq.current += 1;
        setFlags(m.flags);
      }
      else if (m.type === 'mirror') void (m.on ? mirror?.start() : mirror?.stop());
      else if (m.type === 'mirror-refresh') mirror?.snapshot();
      else if (m.type === 'state' && stageRole === 'trusted') onTrustedState(m.state?.pinned?.id ?? null);
    };

    const connect = () => {
      if (!alive || typeof WebSocket === 'undefined') return;
      try {
        ws = new WebSocket(wsUrl(apiUrl, WS_OVERRIDE, path));
      } catch {
        timer = setTimeout(connect, reconnectDelay(attempt++));
        return;
      }
      ws.onopen = () => {
        ws?.send(JSON.stringify({ auth: secret }));
        open = true;
        attempt = 0;
      };
      ws.onmessage = (ev) => onMessage(String(ev.data));
      ws.onclose = () => {
        open = false;
        if (alive) timer = setTimeout(connect, reconnectDelay(attempt++));
      };
      ws.onerror = () => ws?.close();
    };
    connect();

    // Подстраховка на плохой связи: пока WebSocket не открыт, спрашиваем сервер раз в 3 с.
    const poll = setInterval(async () => {
      if (open || !alive) return;
      try {
        if (stageRole === 'client') {
          const s = await createApi({ baseUrl: apiUrl, token, lang }).demoSession();
          setDemo((d) => (d.onCall === s.on_call ? d : { ...d, onCall: s.on_call }));
        } else {
          await switchTrusted(stageCode, stageKey ?? '', apiUrl, lang, stagePersona);
        }
      } catch (e) {
        if (stageRole === 'client' && e instanceof ApiError && (e.status === 404 || e.status === 401)) endStage();
      }
    }, 3000);

    return () => {
      alive = false;
      mirror?.stop();
      clearInterval(poll);
      if (timer) clearTimeout(timer);
      if (ws) {
        ws.onclose = null;
        ws.close();
      }
    };
    // switchTrusted — функция компонента без состояния, в зависимостях не нужна
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stageRole, stagePersona, stageCode, stageKey, stageSessionId, token, apiUrl, lang, endStage]);

  // Флаги новых функций: при входе, смене сервера и возврате в приложение; на сцене сервер присылает их сам.
  // 404 — стенд без флагов, всё выключено. Сбой сети флаги не трогает: иначе функция пропала бы посреди показа.
  // flagsSeq — чтобы медленный ответ не затёр более свежие флаги из WebSocket.
  useEffect(() => {
    if (!ready) return;
    let alive = true;
    const load = () => {
      const seq = ++flagsSeq.current;
      const fresh = () => alive && seq === flagsSeq.current;
      return createApi({ baseUrl: apiUrl, token: null, lang: 'ru' }).flags()
        .then((r) => { if (fresh()) setFlags(r.flags ?? {}); })
        .catch((e) => { if (fresh() && e instanceof ApiError && e.status === 404) setFlags({}); });
    };
    void load();
    const sub = AppState.addEventListener('change', (state) => { if (state === 'active') void load(); });
    return () => {
      alive = false;
      sub.remove();
    };
  }, [ready, apiUrl, token]);

  // Ссылка sabyr://demo/<код>, открытая, когда приложение уже запущено
  useEffect(() => {
    if (Platform.OS === 'web') return;
    const sub = Linking.addEventListener('url', ({ url }) => {
      const appLink = parseAppLink(url);
      if (!appLink) return;
      setStageEnded(false);
      setStageError(null);
      if (appLink.api) setApiUrl(appLink.api);
      void enterStage(appLink.link, appLink.api ?? apiUrl, lang);
    });
    return () => sub.remove();
    // enterStage — функция компонента без состояния, в зависимостях не нужна
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiUrl, lang, setApiUrl]);

  const leaveStageDevice = useCallback(() => {
    setStageEnded(false);
    setStageError(null);
    void AsyncStorage.removeItem(KEYS.stageAt).catch(() => {});
  }, []);

  const joinStage = useCallback(async (code: string) => {
    setStageEnded(false);
    setStageError(null);
    return enterStage({ kind: 'join', code }, apiUrl, lang);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiUrl, lang]);

  // Настоящий звонок: телефон с нативным модулем сам сообщает стенду, пульт и экран сцены видят это сразу.
  // Шлём только смену значения; при ошибке сети — повтор при следующей смене или возврате в приложение.
  const sentCall = useRef<boolean | null>(null);
  const callActive = device.callActive;
  useEffect(() => {
    if (stageRole !== 'client' || !token || callActive === 'unknown') {
      sentCall.current = null;
      return;
    }
    const value = callActive === true;
    if (sentCall.current === value) return;
    sentCall.current = value;
    createApi({ baseUrl: apiUrl, token, lang }).demoSignals(value).catch(() => { sentCall.current = null; });
  }, [stageRole, token, callActive, apiUrl, lang]);

  const login = useCallback(async (clientId: number) => {
    setStageEnded(false);
    const res = await createApi({ baseUrl: apiUrl, token: null, lang }).login(clientId);
    sessionStart.current = Date.now();
    setToken(res.token);
    setClient(res.client);
    setLangState(res.client.lang); // язык интерфейса по умолчанию — язык клиента
    void AsyncStorage.multiSet([[KEYS.token, res.token], [KEYS.lang, res.client.lang]]).catch(() => {});
  }, [apiUrl, lang]);

  const refreshMe = useCallback(async () => {
    if (!token) return;
    setClient(await api.me());
  }, [api, token]);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    void AsyncStorage.setItem(KEYS.lang, next).catch(() => {});
    if (token) {
      createApi({ baseUrl: apiUrl, token, lang: next }).setLang(next).then(setClient).catch(() => {});
    }
  }, [apiUrl, token]);

  const t = useCallback<Translate>((key, params) => translate(lang, key, params), [lang]);

  const describeError = useCallback((e: unknown) => {
    if (e instanceof ApiError) {
      if (e.status === 401) logout();
      if (e.status === 400 && e.code === 'http_400') return translate(lang, 'error.invalid');
      return errorText(lang, e.code);
    }
    return translate(lang, 'error.unknown');
  }, [lang, logout]);

  // «Трубку положили» (флаг recent_call): запоминаем, когда закончился последний звонок — настоящий или из демо-меню.
  const callNow = device.callActive === true || demo.onCall;
  useEffect(() => {
    if (wasOnCall.current && !callNow) callEndedAt.current = Date.now();
    wasOnCall.current = callNow;
  }, [callNow]);

  const currentSignals = useCallback(() => {
    const live = SabyrSignals.getSignals();
    const onCall = live.callActive === true || demo.onCall;
    const recent = flags.recent_call && !onCall && callEndedAt.current !== null
      ? (Date.now() - callEndedAt.current) / 1000 : null;
    return mergeSignals(
      { callActive: live.callActive, screenShared: live.screenShared },
      demo,
      sessionSeconds(sessionStart.current, Date.now()),
      recent,
    );
  }, [demo, flags.recent_call]);

  const value: AppContextValue = {
    ready, api, apiUrl, setApiUrl, token, client, setClient, login, logout, refreshMe,
    lang, setLang, t, describeError, demo, setDemo, device, refreshDevice, currentSignals,
    prefillAccount, setPrefillAccount, stage, stageEnded, stageError, stageTick, joinStage, leaveStageDevice, flags,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
