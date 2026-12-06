#!/usr/bin/env bash
# Сборка APK приложения Sabyr (release, JS внутри — Metro не нужен) без Android SDK и Java на машине.
#
#   scripts/build_apk.sh http://192.168.1.20:18080     # адрес стенда, который откроет телефон
#
# Адрес API вшивается в сборку (EXPO_PUBLIC_API_URL); на месте его можно сменить в скрытом демо-меню
# (пять нажатий или долгое нажатие на логотип). Сборка идёт в копии mobile/ в ~/.cache/sabyr-android-build, рабочее
# дерево не меняется. Первая сборка — около 8 минут и 4 ГБ (образ с NDK и кэш Gradle), повторные — 4–5 минут.
# APK подписан отладочным ключом: ставится на телефон напрямую («Установка из неизвестных источников»).
set -euo pipefail

API_URL="${1:?укажите адрес стенда, например http://192.168.1.20:18080}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
B="${SABYR_APK_DIR:-$HOME/.cache/sabyr-android-build}"
BASE_IMAGE="${ANDROID_IMAGE:-reactnativecommunity/react-native-android:latest}"
IMAGE=sabyr-android-builder
NDK=27.1.12297006   # версия, которую требует React Native; в базовом образе её нет
OUT="$ROOT/mobile/dist-android"

# NDK (около 1 ГБ) ставится в образ один раз: иначе каждая сборка качала его заново,
# и на слабом Wi-Fi площадки сборка зависала на загрузке.
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Первый запуск: собираю образ $IMAGE с NDK $NDK (один раз, около 1 ГБ загрузки)…"
  printf 'FROM %s\nRUN yes | sdkmanager --install "ndk;%s" >/dev/null\n' "$BASE_IMAGE" "$NDK" | docker build -t "$IMAGE" -
fi

mkdir -p "$B/gradlehome" "$OUT"
# копия без веб-сборки и без .env.local (секреты не должны попасть в сборку)
rsync -a --delete --exclude /dist --exclude /dist-android --exclude /e2e/out --exclude /android \
  --exclude '.env*' "$ROOT/mobile/" "$B/mobile/"

cd "$B/mobile"
if [ ! -d android ]; then
  CI=1 EXPO_NO_TELEMETRY=1 npx expo prebuild --platform android --no-install
  # только 64-битные телефоны и эмулятор: вдвое быстрее сборка
  sed -i 's/^reactNativeArchitectures=.*/reactNativeArchitectures=arm64-v8a,x86_64/' android/gradle.properties
  sed -i 's/^org.gradle.jvmargs=.*/org.gradle.jvmargs=-Xmx4g -XX:MaxMetaspaceSize=1g/' android/gradle.properties
fi

# --rerun у бандла: Gradle не видит смену EXPO_PUBLIC_API_URL и иначе оставит старый адрес
docker run --rm -u "$(id -u):$(id -g)" -v "$B":"$B" -w "$B/mobile/android" \
  -e HOME="$B/gradlehome" -e GRADLE_USER_HOME="$B/gradlehome/.gradle" -e CI=1 -e NODE_ENV=production \
  -e EXPO_NO_TELEMETRY=1 -e EXPO_PUBLIC_API_URL="$API_URL" "$IMAGE" \
  ./gradlew :app:createBundleReleaseJsAndAssets --rerun assembleRelease --no-daemon --console=plain -q

BUNDLE="$(find android/app/build/generated -name index.android.bundle | head -1)"
grep -q "$API_URL" "$BUNDLE" || { echo "Адрес $API_URL не попал в бандл — сборка неверная" >&2; exit 1; }
cp android/app/build/outputs/apk/release/app-release.apk "$OUT/sabyr.apk"
echo "Готово: $OUT/sabyr.apk ($(du -h "$OUT/sabyr.apk" | cut -f1)), API: $API_URL"
