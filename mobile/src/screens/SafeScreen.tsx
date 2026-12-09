import { useFocusEffect } from '@react-navigation/native';
import React, { useCallback, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import type { SafeState } from '../api/client';
import { Body, Button, Card, ErrorNote, Heading, Loading, Screen } from '../components/ui';
import { clockTime } from '../lib/call';
import { formatAmountInput, formatMoney, parseAmountInput } from '../lib/money';
import type { ScreenProps } from '../navigation';
import { useApp } from '../state/AppContext';
import { colors, font, fonts, radius, space, noOutline } from '../theme';

/**
 * «Сейф» (флаг safe): сумма, которую нельзя перевести без паузы 24 часа и доверенного лица.
 * Увеличить можно сразу, уменьшить или убрать — только через сутки: это видно на экране до сохранения.
 */
export function SafeScreen({ navigation }: ScreenProps<'Safe'>) {
  const { api, t, describeError } = useApp();
  const [state, setState] = useState<SafeState | null>(null);
  const [amount, setAmount] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useFocusEffect(useCallback(() => {
    let alive = true;
    api.safe().then((s) => {
      if (!alive) return;
      setState(s);
      setAmount(s.amount ? formatAmountInput(String(Math.round(Number(s.amount)))) : '');
    }).catch((e) => { if (alive) setError(describeError(e)); });
    return () => {
      alive = false;
    };
  }, [api, describeError]));

  const run = (call: Promise<SafeState>) => {
    setBusy(true);
    setError(null);
    call.then(setState).catch((e) => setError(describeError(e))).finally(() => setBusy(false));
  };

  const current = state?.amount ? Number(state.amount) : 0;
  const wanted = parseAmountInput(amount);
  const balance = state?.balance ? Number(state.balance) : 0;
  const lower = current > 0 && wanted < current;
  const tooMuch = wanted > balance;

  return (
    <Screen title={t('safe.title')} onBack={() => navigation.goBack()} backLabel={t('common.back')} testID="screen-safe">
      <ErrorNote text={error} />
      {!state && !error ? <Loading label={t('common.loading')} /> : null}
      {state ? (
        <>
          <Card testID="safe-card" style={styles.card}>
            <Heading>{t('safe.lead')}</Heading>
            <Body soft>{t('safe.about')}</Body>
            <View style={styles.now}>
              <Text style={styles.nowLabel}>{t('safe.now')}</Text>
              <Text style={styles.nowValue} testID="safe-current">{current > 0 ? formatMoney(state.amount) : t('safe.none')}</Text>
            </View>
            {state.pending ? (
              <View style={styles.pending} testID="safe-pending">
                <Text style={styles.pendingText}>
                  {t(Number(state.pending.amount) > 0 ? 'safe.pendingLower' : 'safe.pendingRemove', {
                    amount: formatMoney(state.pending.amount), time: clockTime(state.pending.effective_at),
                  })}
                </Text>
                <Button
                  label={t('safe.cancelChange')} variant="secondary" onPress={() => run(api.safeCancel())}
                  disabled={busy} testID="safe-cancel-change"
                />
              </View>
            ) : null}
          </Card>

          <Card style={styles.card}>
            <Text style={styles.label}>{t('safe.amountLabel')}</Text>
            <TextInput
              value={amount} onChangeText={(v) => setAmount(formatAmountInput(v))} keyboardType="number-pad"
              placeholder="0" placeholderTextColor={colors.inkFaint} style={styles.input} testID="safe-amount"
              accessibilityLabel={t('safe.amountLabel')}
            />
            <Body soft testID="safe-hint">
              {tooMuch ? t('safe.tooMuch', { balance: formatMoney(state.balance) })
                : lower ? t('safe.lowerHint') : t('safe.raiseHint')}
            </Body>
            <Button
              label={t(lower ? 'safe.saveLater' : 'safe.save')} onPress={() => run(api.safeSet(wanted))}
              loading={busy} disabled={busy || tooMuch || wanted === current} testID="safe-save"
            />
          </Card>
        </>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  card: { gap: space.md },
  now: { gap: 2 },
  nowLabel: { fontFamily: fonts.medium, fontSize: font.small, lineHeight: 22, color: colors.inkSoft },
  nowValue: { fontFamily: fonts.extra, fontSize: font.title + 2, lineHeight: 36, letterSpacing: -0.8, color: colors.ink },
  pending: { gap: space.sm, backgroundColor: colors.highSoft, borderRadius: radius.card - 8, padding: space.md },
  pendingText: { fontFamily: fonts.medium, fontSize: font.small + 1, lineHeight: 24, color: colors.ink },
  label: { fontFamily: fonts.medium, fontSize: font.small, lineHeight: 22, color: colors.inkSoft },
  input: {
    fontFamily: fonts.bold, fontSize: font.title, color: colors.ink, minHeight: 64, borderRadius: radius.button,
    borderWidth: 1.5, borderColor: colors.line, paddingHorizontal: space.md, backgroundColor: colors.surface, ...noOutline,
  },
});
