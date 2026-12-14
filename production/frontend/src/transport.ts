import type { CheckedDraft } from './payload.ts';

/**
 * Isolated transport for the eventual authenticated endpoint. Not wired to the form.
 * A later integration PR must import the frozen server contract and supply an
 * adapter backed by a verified same-origin cookie session and its CSRF token.
 */
export type Guard = {
  contractFrozen: boolean;
  verifiedSession: boolean;
  csrfToken: string | null;
};

const safeHeader = (value: string) => value.length > 0 && value === value.trim() && !/[\x00-\x1f\x7f]/.test(value);

export async function postRequest(
  payload: unknown,
  idempotencyKey: string,
  guard: Guard,
  fetcher: typeof fetch = fetch,
): Promise<Response> {
  if (!guard.contractFrozen || !guard.verifiedSession ||
      !guard.csrfToken || !safeHeader(guard.csrfToken)) {
    throw new Error('Создание заявки заблокировано до подключения контракта и сессии.');
  }
  if (!/^[A-Za-z0-9._:-]{16,128}$/.test(idempotencyKey)) {
    throw new Error('Для заявки нужен корректный ключ идемпотентности.');
  }
  return fetcher('/v1/requests', {
    method: 'POST',
    mode: 'same-origin',
    credentials: 'same-origin',
    redirect: 'error',
    cache: 'no-store',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': guard.csrfToken,
      'Idempotency-Key': idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
}

export function selectRequestKey(
  previous: { fingerprint: string; key: string } | null,
  normalizedPayload: string,
  generate: () => string,
): { fingerprint: string; key: string } {
  return previous?.fingerprint === normalizedPayload ? previous
    : { fingerprint: normalizedPayload, key: generate() };
}

// Keep local date inputs out of the wire body. Only the normalized UTC period crosses the boundary.
export function createPostBody(draft: CheckedDraft) {
  return {
    workspace_id: draft.workspaceId,
    format: 'post',
    object_url: draft.objectUrl,
    budget_minor: draft.budgetMinor,
    currency: 'RUB',
    period: draft.period,
    authority_confirmed: draft.authorityConfirmed,
    comment: draft.comment,
  } as const;
}
