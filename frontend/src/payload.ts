export type Payload = { object_url: string; budget_minor: number };
export type Validation = { ok: true; payload: Payload } | {
  ok: false; field: 'url' | 'budget'; message: string;
};

export function validate(url: string, rubles: string): Validation {
  const cleanUrl = url.trim();
  if (!/^https:\/\/vk\.com\/wall-[1-9][0-9]*_[1-9][0-9]*$/.test(cleanUrl)) {
    return { ok: false, field: 'url', message: 'Укажите прямую ссылку на запись сообщества: https://vk.com/wall-123_456.' };
  }
  const normalized = rubles.trim().replace(',', '.');
  if (!/^\d{1,6}(?:\.\d{1,2})?$/.test(normalized)) {
    return { ok: false, field: 'budget', message: 'Введите сумму в рублях, не более двух знаков после запятой.' };
  }
  const [whole, fraction = ''] = normalized.split('.');
  const minor = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  if (minor < 10_000 || minor > 10_000_000) {
    return { ok: false, field: 'budget', message: 'Лимит должен быть от 100 до 100 000 ₽.' };
  }
  return { ok: true, payload: { object_url: cleanUrl, budget_minor: minor } };
}

export function selectKey(
  previous: { fingerprint: string; key: string } | null,
  payload: Payload,
  generate: () => string,
): { fingerprint: string; key: string } {
  const fingerprint = JSON.stringify(payload);
  return previous?.fingerprint === fingerprint ? previous : { fingerprint, key: generate() };
}
