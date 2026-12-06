# Сторонние библиотеки экрана сцены

| Файл | Откуда | Лицензия |
|---|---|---|
| `qrcode.js` | QR Code Generator for JavaScript (Kazuhiko Arase) | MIT |
| `rrweb-record.min.js` | `@rrweb/record@2.2.2`, `dist/record.umd.min.cjs` | MIT |
| `rrweb.min.js`, `rrweb.min.css` | `rrweb@2.2.2`, `dist/rrweb.umd.min.cjs` и `dist/style.min.css` | MIT |

rrweb — зеркало экрана добровольца: приложение (веб-версия) подгружает `rrweb-record.min.js` только когда
его сессия «на экране», экран сцены воспроизводит события через `rrweb.Replayer`. Из файлов убрана только
последняя строка `sourceMappingURL`. Обновлять — тем же способом (`npm pack`, распаковать, скопировать),
после копирования проверить `node --check`.
