import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import type { NextSteps } from '../api/client';
import { useApp } from '../state/AppContext';
import { colors, font, fonts, radius, space } from '../theme';
import { Body, Caption, Card, Heading } from './ui';

/**
 * «Что вам скажут дальше» (флаг next_steps): шкала шагов схемы обмана и фраза, которую мошенник скажет следующей.
 * Тексты — шаблоны с сервера на языке клиента. Нет ответа — блока нет: экран паузы работает и без него.
 */
export function NextStepsCard({ transferId, lang, vivid }: { transferId: string; lang: string; vivid: string }) {
  const { api, t } = useApp();
  const [data, setData] = useState<NextSteps | null>(null);

  useEffect(() => {
    let alive = true;
    api.nextSteps(transferId).then((r) => { if (alive) setData(r); }).catch(() => { if (alive) setData(null); });
    return () => {
      alive = false;
    };
  }, [api, transferId, lang]);

  if (!data) return null;
  const label = t('sabyr.nextStep').replace('{n}', String(data.step)).replace('{total}', String(data.total));

  return (
    <Card testID="next-steps" index={2} style={styles.card}>
      <View style={styles.head}>
        <Heading style={styles.flex}>{t('sabyr.nextTitle')}</Heading>
        <View style={[styles.badge, { backgroundColor: vivid }]}>
          <Text style={styles.badgeText} testID="next-steps-step">{label}</Text>
        </View>
      </View>

      <View style={styles.scale} accessibilityLabel={label}>
        {data.steps.map((s) => (
          <View key={s.n} style={[styles.bar, s.state !== 'next' && { backgroundColor: vivid }, s.state === 'done' && styles.barDone]} />
        ))}
      </View>

      <View style={styles.steps}>
        {data.steps.map((s) => (
          <View key={s.n} style={styles.step}>
            <View style={[styles.dot, s.state === 'now' && { backgroundColor: vivid, borderColor: vivid }, s.state === 'done' && styles.dotDone]}>
              <Text style={[styles.dotText, s.state === 'now' && styles.dotTextNow]}>{s.n}</Text>
            </View>
            <View style={styles.flex}>
              <Text style={[styles.stepText, s.state === 'next' && styles.stepNext, s.state === 'now' && styles.stepNow]}>{s.text}</Text>
              {s.state === 'now' ? <Text style={[styles.here, { color: vivid }]}>{t('sabyr.nextNow')}</Text> : null}
            </View>
          </View>
        ))}
      </View>

      <View style={[styles.phrase, { borderLeftColor: vivid }]}>
        <Caption>{t('sabyr.nextPhrase')}</Caption>
        <Text style={styles.quote} testID="next-phrase">«{data.next_phrase}»</Text>
      </View>
      <Body soft>{t('sabyr.nextAdvice')}</Body>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: { gap: space.md },
  flex: { flex: 1 },
  head: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  badge: { borderRadius: radius.button, paddingVertical: 6, paddingHorizontal: 12 },
  badgeText: { fontFamily: fonts.bold, fontSize: font.small, color: '#fff' },
  scale: { flexDirection: 'row', gap: 6 },
  bar: { flex: 1, height: 8, borderRadius: 4, backgroundColor: colors.line },
  barDone: { opacity: 0.45 },
  steps: { gap: space.sm },
  step: { flexDirection: 'row', gap: space.sm, alignItems: 'flex-start' },
  dot: { width: 28, height: 28, borderRadius: 14, borderWidth: 2, borderColor: colors.line, alignItems: 'center', justifyContent: 'center' },
  dotDone: { backgroundColor: colors.line },
  dotText: { fontFamily: fonts.bold, fontSize: font.small - 2, color: colors.inkSoft },
  dotTextNow: { color: '#fff' },
  stepText: { fontFamily: fonts.regular, fontSize: font.body, lineHeight: 24, color: colors.inkSoft },
  stepNow: { fontFamily: fonts.bold, color: colors.ink },
  stepNext: { color: colors.ink },
  here: { fontFamily: fonts.bold, fontSize: font.small - 2, marginTop: 2 },
  phrase: { borderLeftWidth: 3, paddingLeft: space.md, gap: 4 },
  quote: { fontFamily: fonts.medium, fontSize: font.body, lineHeight: 25, color: colors.ink },
});
