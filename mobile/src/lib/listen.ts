// Озвучка реплик помощника (флаг assistant_voice). Только веб: звук играет элемент <audio> браузера.

/** Какая по счёту реплика помощника стоит на месте `index` в общем списке сообщений (или -1 для реплики клиента). */
export function assistantOrder(messages: { role: string }[], index: number): number {
  if (messages[index]?.role !== 'assistant') return -1;
  let n = -1;
  for (let i = 0; i <= index; i += 1) if (messages[i].role === 'assistant') n += 1;
  return n;
}

/** Полный адрес звука: ссылка сервера относительная, адрес API может оканчиваться на «/». */
export function clipUrl(apiUrl: string, path: string): string {
  return apiUrl.replace(/\/+$/, '') + path;
}
