import React, { useState } from 'react';
import { Linking, StyleSheet, Text, View } from 'react-native';

import type { ScamReport } from '../api/client';
import { useApp } from '../state/AppContext';
import { colors, font, fonts, radius, space } from '../theme';
import { Icon } from './Icon';
import { PressableScale } from './Motion';
import { Button } from './ui';

/**
 * «Меня обманули» (флаг report_scam) под строкой состоявшегося перевода: кнопка → подтверждение → счёт получателя
 * помечен, ссылка на черновик заявления (PDF). Приложение ничего никуда не отправляет и не обещает вернуть деньги.
 */
export function ScamReportBlock({ transferId, report, onReported }: {
  transferId: string; report: ScamReport | undefined; onReported: (r: ScamReport) => void;
}) {
  const { api, apiUrl, t, lang, describeError } = useApp();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const send = () => {
    setBusy(true);
    setError(null);
    api.scamReport(transferId)
      .then((r) => { onReported(r); setAsking(false); })
      .catch((e) => setError(describeError(e)))
      .finally(() => setBusy(false));
  };

  if (report) {
    return (
      <View style={styles.box} testID="scammed-done">
        <View style={styles.row}>
          <Icon name="check" size={20} color={colors.accent} stroke={2.4} />
          <Text style={styles.doneText}>{t(report.account_marked === false ? 'scam.doneDemo' : 'scam.done')}</Text>
        </View>
        {/* ссылка открывается сразу по нажатию: Safari не откроет вкладку после ожидания ответа сервера */}
        <PressableScale
          onPress={() => { Linking.openURL(`${apiUrl.replace(/\/+$/, '')}${report.statement_url}?lang=${lang}`).catch(() => {}); }}
          testID="scammed-statement" accessibilityRole="link" style={styles.link} scaleTo={0.98}
        >
          <Text style={styles.linkText}>{t('scam.statement')}</Text>
          <Icon name="arrowUpRight" size={18} color={colors.primary} stroke={2.4} />
        </PressableScale>
        <Text style={styles.hint}>{t('scam.hint')}</Text>
      </View>
    );
  }
  if (asking) {
    return (
      <View style={styles.box} testID="scammed-ask">
        <Text style={styles.askText}>{t('scam.ask')}</Text>
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <View style={styles.buttons}>
          <Button label={t('scam.confirm')} onPress={send} loading={busy} testID="scammed-confirm" style={styles.flex} />
          <Button label={t('common.back')} onPress={() => setAsking(false)} variant="ghost" disabled={busy} testID="scammed-cancel" />
        </View>
      </View>
    );
  }
  return (
    <PressableScale onPress={() => setAsking(true)} testID="scammed-open" accessibilityRole="button" style={styles.open} scaleTo={0.98}>
      <Icon name="info" size={18} color={colors.high} stroke={2.2} />
      <Text style={styles.openText}>{t('scam.open')}</Text>
    </PressableScale>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  box: { gap: space.sm, backgroundColor: colors.highSoft, borderRadius: radius.card - 8, padding: space.md },
  row: { flexDirection: 'row', alignItems: 'flex-start', gap: space.sm },
  doneText: { flex: 1, fontFamily: fonts.semibold, fontSize: font.small + 1, lineHeight: 24, color: colors.ink },
  link: { flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 44 },
  linkText: { fontFamily: fonts.bold, fontSize: font.body, lineHeight: 26, color: colors.primary },
  hint: { fontFamily: fonts.regular, fontSize: font.caption + 1, lineHeight: 21, color: colors.inkSoft },
  askText: { fontFamily: fonts.medium, fontSize: font.small + 1, lineHeight: 24, color: colors.ink },
  error: { fontFamily: fonts.medium, fontSize: font.small, lineHeight: 22, color: colors.high },
  buttons: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  open: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44, alignSelf: 'flex-start' },
  openText: { fontFamily: fonts.semibold, fontSize: font.small + 1, lineHeight: 24, color: colors.high },
});
