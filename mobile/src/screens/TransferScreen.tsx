import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { Icon } from '../components/Icon';
import { PressableScale, Reveal } from '../components/Motion';
import { Button, Caption, ErrorNote, Screen } from '../components/ui';
import { formatAmountInput, formatMoney, normalizeAccount, parseAmountInput } from '../lib/money';
import { recentRecipients, type Recipient } from '../lib/protection';
import { looksLikePhone } from '../lib/call';
import { newRetryKey, withRetry } from '../lib/retry';
import type { ScreenProps } from '../navigation';
import { useApp } from '../state/AppContext';
import { colors, font, fonts, radius, shadow, space, noOutline } from '../theme';

/** Перевод: счёт получателя и сумма. «Продолжить» отправляет перевод на проверку Sabyr. */
export function TransferScreen({ navigation }: ScreenProps<'Transfer'>) {
  const { api, client, t, describeError, currentSignals, prefillAccount, setPrefillAccount, demo, stage, device, flags, stageTick } = useApp();
  const deviceCall = device.callActive === true;   // настоящий звонок, о котором сообщил нативный модуль
  // В живом демо получатель уже заполнен — счёт «мошенника» этой сессии
  const [account, setAccount] = useState(stage?.role === 'client' ? stage.recipient : '');
  const [amount, setAmount] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focus, setFocus] = useState<'account' | 'amount' | null>(null);
  const [recent, setRecent] = useState<Recipient[]>([]);
  // Проверка идёт несколько секунд (модели риска, реестр банков, формулировка причин) — показываем, что происходит
  const [checkStep, setCheckStep] = useState(0);
  useEffect(() => {
    if (!busy) { setCheckStep(0); return undefined; }
    const id = setInterval(() => setCheckStep((n) => Math.min(n + 1, CHECK_STEPS.length - 1)), 1400);
    return () => clearInterval(id);
  }, [busy]);

  // Недавние получатели: пожилому человеку проще нажать на имя, чем набирать номер счёта.
  useEffect(() => {
    let alive = true;
    api.history(100).then((items) => { if (alive) setRecent(recentRecipients(items)); }).catch(() => undefined);
    return () => { alive = false; };
  }, [api]);

  // Сценарий «Фейковый магазин» (флаг fake_shop): пульт выбрал схему без звонка — в форме сумма предоплаты.
  // Подставляется только в пустое поле: то, что человек уже набрал, не трогаем.
  const [scenario, setScenario] = useState<string | null>(null);
  const prefilled = useRef<string | null>(null);   // сумма, которую подставили мы: один раз на включение сценария
  const scenarioOn = !!flags.fake_shop && stage?.role === 'client';
  useEffect(() => {
    const drop = () => {
      setScenario(null);
      const was = prefilled.current;
      prefilled.current = null;
      if (was) setAmount((v) => (v === was ? '' : v));   // сценарий сняли — нашу сумму убираем, чужую не трогаем
    };
    if (!scenarioOn) { drop(); return undefined; }
    let alive = true;
    api.scenario().then((r) => {
      if (!alive) return;
      if (r.kind !== 'fake_shop' || !r.amount) { drop(); return; }
      setScenario(r.kind);
      if (prefilled.current) return;
      const text = formatAmountInput(String(Math.round(Number(r.amount))));
      prefilled.current = text;
      setAmount((v) => v || text);
    }).catch(() => { if (alive) setScenario(null); });
    return () => { alive = false; };
  }, [scenarioOn, api, stageTick]);

  // Счёт, выбранный в демо-меню, подставляется в форму один раз.
  useEffect(() => {
    if (prefillAccount) {
      setAccount(prefillAccount);
      setPrefillAccount(null);
    }
  }, [prefillAccount, setPrefillAccount]);

  const value = parseAmountInput(amount);
  // Получатель — номер телефона или номер счёта; что именно, решает сервер.
  const ready = (looksLikePhone(account) || normalizeAccount(account).length >= 16) && value > 0;

  const retryKey = useRef<{ what: string; key: string } | null>(null);   // флаг auto_retry

  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      // Сигналы снимаются в момент нажатия «Продолжить».
      const to = normalizeAccount(account);
      const signals = currentSignals();
      // Флаг auto_retry: ответ потерялся в сети — повторяем сами с тем же ключом (сервер отдаст тот же перевод),
      // на экране всё это время «Проверяем…», а не ошибка.
      // Ключ тот же, пока не изменились получатель и сумма: если ошибка всё же показана и человек нажал ещё раз,
      // сервер отдаст уже созданный перевод.
      let key: string | undefined;
      if (flags.auto_retry) {
        const what = `${to}|${value}`;
        if (retryKey.current?.what !== what) retryKey.current = { what, key: newRetryKey() };
        key = retryKey.current.key;
      }
      const state = key
        ? await withRetry(() => api.check(to, value, signals, key))
        : await api.check(to, value, signals);
      navigation.replace(state.action === 'allow' ? 'Confirm' : 'Sabyr', { transfer: state });
    } catch (e) {
      setError(describeError(e));
      setBusy(false);
    }
  };

  return (
    <Screen
      title={t('transfer.title')} onBack={() => navigation.goBack()} backLabel={t('common.back')}
      testID="screen-transfer"
      footer={
        <View style={styles.footer}>
          {busy ? (
            <View style={styles.check} testID="check-steps" accessibilityLiveRegion="polite">
              {CHECK_STEPS.map((key, i) => (
                <View key={key} style={styles.checkRow}>
                  <View style={[styles.checkDot, i < checkStep && styles.checkDotDone, i === checkStep && styles.checkDotNow]} />
                  <Text style={[styles.checkText, i > checkStep && styles.checkTextLater]}>{t(key)}</Text>
                </View>
              ))}
            </View>
          ) : null}
          <Button
            label={busy ? t('transfer.checking') : t('transfer.continue')} onPress={() => void submit()}
            disabled={!ready || busy} testID="transfer-continue" icon={busy ? undefined : 'arrowRight'}
          />
        </View>
      }
    >
      {scenario === 'fake_shop' ? (
        <Reveal style={styles.signals}>
          <View testID="scenario-note" style={styles.signalsInner}>
            <View style={styles.signal}>
              <Icon name="info" size={20} color={colors.primary} />
              <Text style={styles.signalText}>{t('transfer.scenarioFakeShop')}</Text>
            </View>
          </View>
        </Reveal>
      ) : null}

      <Reveal style={[styles.field, styles.amountField, focus === 'amount' && styles.fieldFocus]}>
        <Caption>{t('transfer.amount')}</Caption>
        <View style={styles.amountRow}>
          <TextInput
            value={amount} onChangeText={(v) => setAmount(formatAmountInput(v))} testID="input-amount"
            placeholder={t('transfer.amountPlaceholder')} placeholderTextColor={colors.disabled}
            keyboardType="number-pad" inputMode="numeric" style={[styles.input, styles.amount]}
            accessibilityLabel={t('transfer.amount')}
            onFocus={() => setFocus('amount')} onBlur={() => setFocus(null)}
          />
          <Text style={styles.currency}>₸</Text>
        </View>
        <Text style={styles.hint}>
          {t('transfer.available', { amount: formatMoney(client?.account?.balance) })}
        </Text>
      </Reveal>

      <Reveal index={1} style={[styles.field, focus === 'account' && styles.fieldFocus]}>
        <Caption>{t('transfer.recipient')}</Caption>
        <TextInput
          value={account} onChangeText={(v) => setAccount(v.toUpperCase())} testID="input-account"
          placeholder={t('transfer.recipientPlaceholder')} placeholderTextColor={colors.disabled}
          autoCapitalize="characters" autoCorrect={false} style={styles.input}
          accessibilityLabel={t('transfer.recipient')}
          onFocus={() => setFocus('account')} onBlur={() => setFocus(null)}
        />
      </Reveal>

      {recent.length > 0 ? (
        <Reveal index={2} style={styles.recent}>
          <Caption style={styles.recentTitle}>{t('transfer.recent')}</Caption>
          <View style={styles.recentRow}>
            {recent.map((r) => {
              const active = normalizeAccount(account) === r.account;
              return (
                <PressableScale
                  key={r.account} onPress={() => setAccount(r.account)} testID="recent-recipient"
                  accessibilityRole="button" accessibilityLabel={r.name} scaleTo={0.96}
                  style={[styles.chip, active && styles.chipActive]}
                >
                  <View style={[styles.chipAvatar, active && styles.chipAvatarActive]}>
                    <Text style={[styles.chipLetter, active && styles.chipLetterActive]}>{r.name.slice(0, 1)}</Text>
                  </View>
                  <Text style={styles.chipName} numberOfLines={1}>{r.name}</Text>
                </PressableScale>
              );
            })}
          </View>
        </Reveal>
      ) : null}

      {demo.onCall || deviceCall || demo.screenShare ? (
        <Reveal index={2} style={styles.signals}>
          <View testID="signals-note" style={styles.signalsInner}>
            {demo.onCall || deviceCall ? (
              <View style={styles.signal}>
                <Icon name="phone" size={20} color={colors.primary} />
                <Text style={styles.signalText}>{t(deviceCall ? 'transfer.signalCallDevice' : 'transfer.signalCall')}</Text>
              </View>
            ) : null}
            {demo.screenShare ? (
              <View style={styles.signal}>
                <Icon name="screen" size={20} color={colors.primary} />
                <Text style={styles.signalText}>{t('transfer.signalScreen')}</Text>
              </View>
            ) : null}
          </View>
        </Reveal>
      ) : null}

      <ErrorNote text={error} />
    </Screen>
  );
}

/** Что Sabyr делает, пока клиент ждёт: шаги настоящей проверки, по порядку. */
const CHECK_STEPS = ['transfer.checkRecipient', 'transfer.checkLedger', 'transfer.checkSigns'] as const;

const styles = StyleSheet.create({
  footer: { gap: space.sm + 2 },
  check: { gap: 8, backgroundColor: colors.accentSoft, borderRadius: radius.card, paddingHorizontal: space.md, paddingVertical: space.sm + 4 },
  checkRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  checkDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.surface, borderWidth: 2, borderColor: colors.accent, opacity: 0.45 },
  checkDotNow: { opacity: 1, backgroundColor: colors.surface },
  checkDotDone: { opacity: 1, backgroundColor: colors.accent },
  checkText: { flex: 1, fontFamily: fonts.medium, fontSize: font.small, color: colors.ink },
  checkTextLater: { color: colors.inkSoft },
  field: {
    gap: 4, backgroundColor: colors.surface, borderRadius: radius.card, paddingHorizontal: space.md + 4,
    paddingTop: space.md, paddingBottom: space.sm + 2, borderWidth: 2, borderColor: 'transparent', ...shadow.card,
  },
  fieldFocus: { borderColor: colors.primary },
  amountField: { paddingBottom: space.md },
  amountRow: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  input: {
    flex: 1, minHeight: 52, minWidth: 0, ...noOutline, padding: 0,
    fontFamily: fonts.semibold, fontSize: font.lead, letterSpacing: 0.2, color: colors.ink,
  },
  amount: {
    fontFamily: fonts.extra, fontSize: font.huge, minHeight: 64, letterSpacing: -1.4, fontVariant: ['tabular-nums'],
  },
  currency: { fontFamily: fonts.bold, fontSize: font.title + 4, color: colors.inkFaint },
  hint: { fontFamily: fonts.regular, fontSize: font.small, lineHeight: 22, color: colors.inkSoft },
  recent: { gap: space.sm },
  recentTitle: { fontSize: font.small, marginLeft: 4 },
  recentRow: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  chip: {
    flexDirection: 'row', alignItems: 'center', gap: space.sm, minHeight: 56, paddingLeft: 8, paddingRight: space.md,
    borderRadius: 28, backgroundColor: colors.surface, borderWidth: 2, borderColor: 'transparent', ...shadow.card,
  },
  chipActive: { borderColor: colors.primary },
  chipAvatar: {
    width: 40, height: 40, borderRadius: 20, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center',
  },
  chipAvatarActive: { backgroundColor: colors.primary },
  chipLetter: { fontFamily: fonts.bold, fontSize: font.body, color: colors.primary },
  chipLetterActive: { color: colors.onPrimary },
  chipName: { fontFamily: fonts.semibold, fontSize: font.small + 1, color: colors.ink, maxWidth: 190 },
  signals: { backgroundColor: colors.primarySoft, borderRadius: radius.button, padding: space.md },
  signalsInner: { gap: space.sm },
  signal: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  signalText: { flex: 1, fontFamily: fonts.medium, fontSize: font.small, lineHeight: 23, color: colors.primary },
});
