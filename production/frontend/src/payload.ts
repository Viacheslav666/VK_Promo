export type Draft = {
  workspaceId: string;
  objectUrl: string;
  rubles: string;
  start: string;
  end: string;
  authorityConfirmed: boolean;
  comment: string;
};

export type CheckedDraft = {
  workspaceId: string;
  objectUrl: string;
  budgetMinor: number;
  start: string;
  end: string;
  authorityConfirmed: true;
  comment: string;
};

export type Validation = { ok: true; draft: CheckedDraft } |
  { ok: false; fields: Partial<Record<keyof Draft, string>> };

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

function calendarDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value + 'T00:00:00.000Z');
  return Number.isFinite(parsed.valueOf()) && parsed.toISOString().slice(0, 10) === value;
}

export function checkDraft(input: Draft): Validation {
  const fields: Partial<Record<keyof Draft, string>> = {};
  const workspaceId = input.workspaceId.trim().toLowerCase();
  if (!uuid.test(workspaceId) || workspaceId === '00000000-0000-0000-0000-000000000000') {
    fields.workspaceId = 'Укажите UUID тестового пространства.';
  }
  const objectUrl = input.objectUrl.trim();
  if (!/^https:\/\/vk\.com\/wall-[1-9]\d{0,18}_[1-9]\d{0,18}$/.test(objectUrl)) {
    fields.objectUrl = 'Укажите прямую ссылку на запись сообщества: https://vk.com/wall-123_456.';
  }
  const parts = /^(\d{1,12})(?:[,.](\d{1,2}))?$/.exec(input.rubles.trim());
  const budgetMinor = parts ? Number(parts[1]) * 100 + Number((parts[2] ?? '').padEnd(2, '0')) : 0;
  if (!parts || !Number.isSafeInteger(budgetMinor)) {
    fields.rubles = 'Укажите бюджет в рублях, не более двух знаков после запятой.';
  } else if (budgetMinor < 10_000 || budgetMinor > 10_000_000) {
    fields.rubles = 'Укажите бюджет от 100 до 100 000 ₽.';
  }
  if (!calendarDate(input.start)) fields.start = 'Укажите дату начала.';
  if (!calendarDate(input.end) || input.end < input.start) fields.end = 'Укажите дату не раньше начала.';
  if (!input.authorityConfirmed) fields.authorityConfirmed = 'Подтвердите полномочия для тестового примера.';
  const comment = input.comment.trim();
  if ([...comment].length > 500) fields.comment = 'Сократите комментарий до 500 символов.';
  if (Object.keys(fields).length) return { ok: false, fields };
  return { ok: true, draft: { workspaceId, objectUrl, budgetMinor, start: input.start, end: input.end, authorityConfirmed: true, comment } };
}
