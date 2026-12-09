# Sabyr SDK

Три функции, чтобы встроить паузу Sabyr в чужое банковское приложение — веб или WebView. Один файл
(`sabyr-sdk.js`, ES-модуль), без зависимостей, типы — в `sabyr-sdk.d.ts`.

| Функция | Что делает |
|---|---|
| `collectSignals({ onCall, screenShare, recentCallSeconds })` | Сигналы устройства в формате API. Звонок и показ экрана передаёт приложение банка из своего нативного слоя (браузер о них не знает), время в приложении SDK считает сам |
| `checkTransfer({ recipientAccount, amount, signals })` | Проверка перевода: `action` — `allow` (можно исполнять), `warn` (предупреждение) или `pause` (пауза и доверенное лицо), оценка риска и причины |
| `showPause(check, { container })` | Экран паузы: причины, таймер, ответ доверенного лица, кнопки. Возвращает исход — `confirmed`, `cancelled` или `replaced` (в том же контейнере открыт экран другого перевода) |

## Встраивание

```js
import { createSabyr } from './sabyr-sdk.js';

const sabyr = createSabyr({ baseUrl: 'https://sabyr.bank.kz', token: clientToken, lang: 'kz' });

const signals = sabyr.collectSignals({ onCall: phone.isCallActive() });
const check = await sabyr.checkTransfer({ recipientAccount, amount, signals });
const outcome = await sabyr.showPause(check, { container: document.getElementById('sabyr') });
if (outcome === 'confirmed') bank.executeTransfer();
```

Полный пример «чужого приложения» — [example/index.html](example/index.html): вся работа с Sabyr занимает
двадцать строк. На поднятом стенде он открывается по адресу `/sdk/example/?code=<код сцены>` и входит в отдельную
демо-сессию (она считается среди сессий зала и видна в кабинете банка).

## Что важно знать

- **Деньги SDK не двигает.** Исполнение перевода остаётся за банком. На стенде backend Sabyr заодно играет роль
  банка, поэтому там подтверждение сразу исполняет перевод.
- **Токен клиента** (`token`) банк получает сам — так же, как для остальных своих API. На стенде это токен демо-сессии.
- **Средний риск (`warn`)** — сервер разрешает подтвердить перевод только после разговора с ИИ-помощником. Чата
  помощника в SDK нет: кнопка «подтвердить» на экране остаётся выключенной, клиент может только отменить перевод.
  Банк либо открывает своего помощника (`POST /api/assistant/messages`), либо оставляет при `warn` только отмену.
- **Сервер перестал отвечать во время паузы** — `showPause` после пяти неудач подряд отклоняет Promise с `SabyrError`.
- **Sabyr недоступен** — функции бросают `SabyrError` с кодом (`network`, `http_503`…). Что делать с переводом
  в этом случае, решает банк: пример показывает сообщение и перевод не исполняет.
- **Экран паузы** — простой HTML с классами `sabyr-*`; оформление можно переопределить своими стилями.
  Помощника (диалог с ИИ) в SDK нет: это отдельный вызов `POST /api/assistant/message`, см. `docs/openapi.yaml`.
- **Нативные приложения** (iOS, Android без WebView): SDK — образец контракта. Те же три шага делаются
  вызовами REST из `docs/openapi.yaml`; нативный сбор сигнала о звонке показан в приложении Sabyr (`mobile/`).

## Проверка

```bash
make test-sdk        # node --test, в сеть не ходит
```

Копия `sabyr-sdk.js` и примера лежит в `mobile/public/sdk/` — оттуда их раздаёт стенд. После правки SDK
выполните `make sdk` (копирует файлы); тест проверяет, что копия не разошлась с пакетом.
