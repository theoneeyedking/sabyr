import {
  newDeviceId, parseAppLink, parseStageCode, queryParam, parseStageLink, reconnectDelay, resolveOrigin, wsUrl,
} from '../stage';

describe('ссылки живого демо', () => {
  test('доброволец: /demo/<код>', () => {
    expect(parseStageLink('/demo/Ab3_x-9')).toEqual({ kind: 'join', code: 'Ab3_x-9' });
    expect(parseStageLink('/demo/Ab3_x-9/')).toEqual({ kind: 'join', code: 'Ab3_x-9' });
  });

  test('ведущий в роли доверенного лица: ключ только из #key', () => {
    expect(parseStageLink('/demo/abcd12/trusted', '#key=s3cret')).toEqual({ kind: 'trusted', code: 'abcd12', key: 's3cret' });
    expect(parseStageLink('/demo/abcd12/trusted', '')).toBeNull();
    expect(parseStageLink('/demo/abcd12/recipient', '#key=s3cret'))
      .toEqual({ kind: 'trusted', code: 'abcd12', key: 's3cret', persona: 'recipient' });
    expect(parseStageLink('/demo/abcd12/recipient', '')).toBeNull();
  });

  test('остальные адреса — не демо', () => {
    expect(parseStageLink('/')).toBeNull();
    expect(parseStageLink('/pitch/')).toBeNull();
    expect(parseStageLink('/demo/')).toBeNull();
    expect(parseStageLink('/demo/a b')).toBeNull();
    expect(parseStageLink('/demo/abcd/other')).toBeNull();
  });
});

describe('ссылка для приложения и код сцены', () => {
  test('sabyr://demo/<код> с адресом стенда', () => {
    expect(parseAppLink('sabyr://demo/Ab3_x-9?api=http://192.168.1.20:18080/')).toEqual({
      link: { kind: 'join', code: 'Ab3_x-9' }, api: 'http://192.168.1.20:18080',
    });
    expect(parseAppLink('sabyr://demo/abcd12')).toEqual({ link: { kind: 'join', code: 'abcd12' }, api: null });
    expect(parseAppLink('sabyr://demo/abcd12/trusted?api=https://demo.kz#key=k')).toEqual({
      link: { kind: 'trusted', code: 'abcd12', key: 'k' }, api: 'https://demo.kz',
    });
  });

  test('чужие и опасные адреса не принимаются', () => {
    expect(parseAppLink('https://demo.kz/demo/abcd12')).toBeNull();
    expect(parseAppLink('sabyr://pitch')).toBeNull();
    expect(parseAppLink('sabyr://demo/abcd12?api=javascript:alert(1)')?.api).toBeNull();
  });

  test('разбор параметров без URLSearchParams (в React Native он не работает)', () => {
    expect(queryParam('?api=http%3A%2F%2F10.0.0.5%3A18080&x=1', 'api')).toBe('http://10.0.0.5:18080');
    expect(queryParam('#key=a%2Bb', 'key')).toBe('a+b');
    expect(queryParam('key', 'key')).toBe('');
    expect(queryParam('a=1', 'key')).toBeNull();
    expect(queryParam('key=%E0%A4%A', 'key')).toBeNull();
  });

  test('код руками или вставленная ссылка', () => {
    expect(parseStageCode('  Ab3_x-9 ')).toBe('Ab3_x-9');
    expect(parseStageCode('http://192.168.1.20:18080/demo/Ab3_x-9')).toBe('Ab3_x-9');
    expect(parseStageCode('a b')).toBeNull();
    expect(parseStageCode('')).toBeNull();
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
