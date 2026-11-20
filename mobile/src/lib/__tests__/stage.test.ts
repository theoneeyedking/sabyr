import { newDeviceId, parseStageLink, reconnectDelay, resolveOrigin, wsUrl } from '../stage';

describe('ссылки живого демо', () => {
  test('доброволец: /demo/<код>', () => {
    expect(parseStageLink('/demo/Ab3_x-9')).toEqual({ kind: 'join', code: 'Ab3_x-9' });
    expect(parseStageLink('/demo/Ab3_x-9/')).toEqual({ kind: 'join', code: 'Ab3_x-9' });
  });

  test('ведущий в роли доверенного лица: ключ только из #key', () => {
    expect(parseStageLink('/demo/abcd12/trusted', '#key=s3cret')).toEqual({ kind: 'trusted', code: 'abcd12', key: 's3cret' });
    expect(parseStageLink('/demo/abcd12/trusted', '')).toBeNull();
  });

  test('остальные адреса — не демо', () => {
    expect(parseStageLink('/')).toBeNull();
    expect(parseStageLink('/pitch/')).toBeNull();
    expect(parseStageLink('/demo/')).toBeNull();
    expect(parseStageLink('/demo/a b')).toBeNull();
    expect(parseStageLink('/demo/abcd/other')).toBeNull();
  });
});

describe('WebSocket', () => {
  test('по умолчанию — хост API', () => {
    expect(wsUrl('https://sabyr.kz', undefined, '/ws/demo?token=t')).toBe('wss://sabyr.kz/ws/demo?token=t');
    expect(wsUrl('http://localhost:18000/', '', '/ws/demo')).toBe('ws://localhost:18000/ws/demo');
  });

  test('отдельный адрес из EXPO_PUBLIC_WS_URL', () => {
    expect(wsUrl('http://localhost:18000', 'ws://localhost:8002/', '/ws/demo')).toBe('ws://localhost:8002/ws/demo');
  });

  test('переподключение не реже чем раз в 8 с', () => {
    expect([0, 1, 2, 3, 10].map(reconnectDelay)).toEqual([1000, 2000, 4000, 8000, 8000]);
  });
});

test('идентификатор телефона', () => {
  const id = newDeviceId();
  expect(id).toMatch(/^[a-z0-9]{24}$/);
  expect(newDeviceId()).not.toBe(id);
});

test('API на том же домене', () => {
  expect(resolveOrigin('origin', 'https://sabyr.kz/')).toBe('https://sabyr.kz');
  expect(resolveOrigin('http://localhost:8000', 'https://sabyr.kz')).toBe('http://localhost:8000');
});
