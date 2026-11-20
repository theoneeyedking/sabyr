# Шрифт Onest (урезанный)

Onest © 2021 The Onest Project Authors, лицензия SIL Open Font License 1.1 (https://openfontlicense.org).
Исходники — пакет `@expo-google-fonts/onest`.

Файлы урезаны (`pyftsubset` из fonttools), чтобы приложение быстрее открывалось на мобильном интернете:
базовая латиница и Latin-1, кириллица U+0400–04FF (все казахские буквы), типографские знаки, ₸, ₽, №, стрелки.
Из типографских таблиц оставлены kern, liga, calt, case, tnum, lnum, pnum; хинтинг убран.

Пересоздать (нужен Docker):

```bash
cd mobile
docker run --rm -v "$PWD":/w -w /w python:3.12-slim sh -c "pip install -q fonttools; \
for w in 400Regular 500Medium 600SemiBold 700Bold 800ExtraBold; do \
pyftsubset node_modules/@expo-google-fonts/onest/\$w/Onest_\$w.ttf \
--unicodes='U+0020-007E,U+00A0-00FF,U+0131,U+0152-0153,U+02C6,U+02DA,U+02DC,U+0400-04FF,U+2010-2027,U+2030-203A,U+20B8,U+20BD,U+2116,U+2122,U+2190-2193,U+2212,U+25CF,U+2713' \
--layout-features='kern,liga,calt,case,tnum,lnum,pnum' --no-hinting --desubroutinize \
--output-file=assets/fonts/Onest_\$w.ttf; done"
```
