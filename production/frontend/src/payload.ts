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
  period: { starts_at: string; ends_at: string };
  authorityConfirmed: true;
  comment: string | null;
};

export type Validation = { ok: true; draft: CheckedDraft } |
  { ok: false; fields: Partial<Record<keyof Draft, string>> };

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

function calendarDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value + 'T00:00:00.000Z');
  return Number.isFinite(parsed.valueOf()) && parsed.toISOString().slice(0, 10) === value;
}

const moscowClock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/Moscow', calendar: 'iso8601', numberingSystem: 'latn',
  year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});

function localMoscowTime(instant: number): number {
  const values = Object.fromEntries(moscowClock.formatToParts(instant).map(part => [part.type, part.value]));
  return Date.parse(`${values.year.padStart(4, '0')}-${values.month}-${values.day}T${values.hour}:${values.minute}:${values.second}Z`);
}

function moscowBoundary(day: string, nextDay: boolean): string | null {
  const midnight = new Date(day + 'T00:00:00Z');
  if (nextDay) midnight.setUTCDate(midnight.getUTCDate() + 1);
  if (midnight.getUTCFullYear() > 9999 || midnight.getUTCFullYear() < 1) return null;
  const wall = midnight.valueOf();
  const dayMs = 86_400_000;
  const candidates = [-dayMs, 0, dayMs].map(delta => {
    const probe = wall + delta;
    return wall - (localMoscowTime(probe) - probe);
  }).filter(instant => localMoscowTime(instant) === wall);
  // A repeated midnight uses its first instant; a missing midnight fails closed.
  return candidates.length ? new Date(Math.min(...candidates)).toISOString() : null;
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
  const startsAt = calendarDate(input.start) ? moscowBoundary(input.start, false) : null;
  const endsAt = calendarDate(input.end) ? moscowBoundary(input.end, true) : null;
  if (!startsAt) fields.start = 'Укажите допустимую дату начала.';
  if (!endsAt || input.end < input.start) fields.end = 'Укажите дату не раньше начала.';
  if (!input.authorityConfirmed) fields.authorityConfirmed = 'Подтвердите полномочия для тестового примера.';
  const comment = input.comment.replace(/\r\n?/g, '\n').replace(/^[ \t\n]+|[ \t\n]+$/g, '');
  if (/[\u0000\uD800-\uDFFF]/u.test(comment)) fields.comment = 'Комментарий содержит недопустимый символ.';
  if ([...comment].length > 500) fields.comment = 'Сократите комментарий до 500 символов.';
  if (Object.keys(fields).length || !startsAt || !endsAt) return { ok: false, fields };
  return { ok: true, draft: { workspaceId, objectUrl, budgetMinor, start: input.start, end: input.end, period: { starts_at: startsAt, ends_at: endsAt }, authorityConfirmed: true, comment: comment || null } };
}
