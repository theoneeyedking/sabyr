import { assistantOrder, clipUrl } from '../listen';

describe('озвучка реплик помощника', () => {
  it('номер реплики помощника по порядку', () => {
    const m = [{ role: 'assistant' }, { role: 'user' }, { role: 'assistant' }];
    expect(assistantOrder(m, 0)).toBe(0);
    expect(assistantOrder(m, 1)).toBe(-1);
    expect(assistantOrder(m, 2)).toBe(1);
    expect(assistantOrder(m, 5)).toBe(-1);
  });

  it('адрес звука', () => {
    expect(clipUrl('https://demo.kz/', '/api/speech/abc')).toBe('https://demo.kz/api/speech/abc');
  });
});
