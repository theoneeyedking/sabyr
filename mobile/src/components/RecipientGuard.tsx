import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import type { RecipientGuard } from '../api/client';
import { useApp } from '../state/AppContext';
import { colors, font, fonts, shadow, space } from '../theme';
import { Icon } from './Icon';
import { Reveal } from './Motion';
import { Button } from './ui';

/**
 * Sabyr для получателя (флаг recipient_guard): владелец счёта, похожего на транзитный, видит предупреждение
 * об ответственности и кнопку «Это не мои операции — сообщить в банк». Признаки считает сервер по правилам.
 * Нет ответа или счёт обычный — карточки нет.
 */
export function RecipientGuardCard({ active }: { active: boolean }) {
  const { api, t, lang, stage, stageTick } = useApp();
  const [data, setData] = useState<RecipientGuard | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!active) {
      setData(null);
      return undefined;
    }
    let alive = true;
    api.recipientGuard().then((r) => { if (alive) setData(r); }).catch(() => { if (alive) setData(null); });
    return () => {
      alive = false;
    };
  }, [active, api, lang, stageTick]);

  const report = useCallback(() => {
    setBusy(true);
    api.recipientGuardReport().then(setData).catch(() => {}).finally(() => setBusy(false));
  }, [api]);

  if (!active || !data?.show) return null;
  const reported = !!data.reported_at;

  return (
    <Reveal>
      <View style={styles.card} testID="recipient-guard">
        <View style={styles.head}>
          <View style={styles.icon}>
            <Icon name="info" size={26} color={colors.onPrimary} />
          </View>
          <Text style={styles.title}>{t('recipient.title')}</Text>
        </View>
        <Text style={styles.text}>{t('recipient.lead')}</Text>
        <View style={styles.signs}>
          {(data.signs ?? []).map((s) => (
            <View key={s.code} style={styles.sign} testID="recipient-sign">
              <View style={styles.dot} />
              <Text style={styles.signText}>{s.text}</Text>
            </View>
          ))}
        </View>
        <Text style={styles.counts} testID="recipient-counts">
          {t('recipient.counts', { n: data.incoming_24h ?? 0, m: data.senders ?? 0 })}
        </Text>
        <Text style={styles.law} testID="recipient-law">{t('recipient.law')}</Text>
        {reported ? (
          <View style={styles.done} testID="recipient-reported">
            <Icon name="check" size={22} color={colors.onPrimary} />
            <Text style={styles.doneText}>{t('recipient.reported')}</Text>
          </View>
        ) : (
          <Button label={t('recipient.report')} onPress={report} loading={busy} variant="secondary" testID="recipient-report" />
        )}
        {stage ? <Text style={styles.demo} testID="recipient-demo">{t('recipient.demo')}</Text> : null}
      </View>
    </Reveal>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.high, borderRadius: 28, padding: space.md + 4, gap: space.md, ...shadow.raised },
  head: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  icon: {
    width: 48, height: 48, borderRadius: 17, backgroundColor: 'rgba(255,255,255,0.18)',
    alignItems: 'center', justifyContent: 'center',
  },
  title: { flex: 1, fontFamily: fonts.bold, fontSize: font.lead, lineHeight: 30, letterSpacing: -0.3, color: colors.onPrimary },
  text: { fontFamily: fonts.regular, fontSize: font.small + 1, lineHeight: 24, color: colors.onPrimary },
  signs: { gap: space.sm },
  sign: { flexDirection: 'row', gap: space.sm, alignItems: 'flex-start' },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.onPrimary, marginTop: 9 },
  signText: { flex: 1, fontFamily: fonts.medium, fontSize: font.small + 1, lineHeight: 24, color: colors.onPrimary },
  counts: { fontFamily: fonts.medium, fontSize: font.small, lineHeight: 22, color: 'rgba(255,255,255,0.85)' },
  law: {
    fontFamily: fonts.bold, fontSize: font.small + 1, lineHeight: 24, color: colors.onPrimary,
    backgroundColor: 'rgba(0,0,0,0.16)', borderRadius: 16, padding: space.md,
  },
  done: { flexDirection: 'row', gap: space.sm, alignItems: 'flex-start' },
  doneText: { flex: 1, fontFamily: fonts.medium, fontSize: font.small + 1, lineHeight: 24, color: colors.onPrimary },
  demo: { fontFamily: fonts.medium, fontSize: font.small - 2, lineHeight: 20, color: 'rgba(255,255,255,0.72)' },
});
