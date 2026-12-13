import { useRef, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { selectKey, validate } from './payload.ts';
import './style.css';

type Request = { id: string; object_url: string; canonical_post_id: string; budget_minor: number; currency: 'RUB'; status: string; version: number };
const formatMoney = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB' });
const statuses: Record<string, string> = { awaiting_payment: 'Ожидает оплаты', submitted: 'Подана', canceled: 'Отменена' };
const errorText: Record<string, string> = {
  active_duplicate: 'Для этой записи уже есть открытая заявка.',
  duplicate_active_request: 'Для этой записи уже есть открытая заявка.',
  idempotency_conflict: 'Эти данные не совпадают с первой попыткой отправки.',
};

async function readResponse(response: Response): Promise<Request> {
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(errorText[data?.error?.code] ||
      (response.status === 409 ? 'Заявка на эту запись уже существует или данные изменились.' :
       response.status === 422 ? 'Проверьте ссылку и сумму.' :
       'Не удалось получить ответ от стенда. Попробуйте ещё раз.'));
  }
  if (!data || typeof data.id !== 'string' || typeof data.budget_minor !== 'number' ||
      typeof data.status !== 'string' || typeof data.object_url !== 'string') {
    throw new Error('Стенд вернул неожиданный ответ. Попробуйте ещё раз.');
  }
  return data;
}

function App() {
  const [url, setUrl] = useState('');
  const [budget, setBudget] = useState('');
  const [record, setRecord] = useState<Request | null>(null);
  const [error, setError] = useState<{ field?: 'url' | 'budget'; message: string } | null>(null);
  const [busy, setBusy] = useState<'create' | 'read' | null>(null);
  const urlInput = useRef<HTMLInputElement>(null);
  const budgetInput = useRef<HTMLInputElement>(null);
  const last = useRef<{ fingerprint: string; key: string } | null>(null);
  const pending = useRef(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current) return;
    const valid = validate(url, budget);
    if (!valid.ok) {
      setError(valid);
      (valid.field === 'url' ? urlInput : budgetInput).current?.focus();
      return;
    }
    const key = selectKey(last.current, valid.payload, () => crypto.randomUUID());
    last.current = key;
    pending.current = true;
    setBusy('create');
    setError(null);
    try {
      const result = await readResponse(await fetch('/v1/demo/requests', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key.key },
        body: JSON.stringify(valid.payload),
        signal: AbortSignal.timeout(12_000),
      }));
      setRecord(result);
    } catch (reason) {
      setError({ message: reason instanceof Error && reason.name === 'Error' ? reason.message :
        'Стенд не отвечает. Повторите отправку с теми же данными, чтобы не создать дубль.' });
    } finally {
      pending.current = false;
      setBusy(null);
    }
  }

  async function refresh() {
    if (!record || pending.current) return;
    pending.current = true;
    setBusy('read');
    setError(null);
    try {
      setRecord(await readResponse(await fetch('/v1/demo/requests/' + encodeURIComponent(record.id), {
        signal: AbortSignal.timeout(12_000),
      })));
    } catch {
      setError({ message: 'Не удалось обновить статус. На тестовом стенде заявки сбрасываются при перезапуске.' });
    } finally {
      pending.current = false;
      setBusy(null);
    }
  }

  return <main className="container">
    <header>
      <p className="eyebrow">КАБИНЕТ ПРОДВИЖЕНИЯ</p>
      <h1>Продвижение записей ВКонтакте</h1>
      <p className="lede">Создайте тестовую заявку на продвижение записи через VK Рекламу и проверьте её статус.</p>
    </header>
    <aside className="notice" aria-label="Режим работы">
      <strong>Демонстрационный стенд</strong>
      <span>Деньги не списываются, реклама не запускается. Не вводите личные данные.</span>
    </aside>
    <div className="columns">
      <section className="card" aria-labelledby="create-heading">
        <h2 id="create-heading">Новая заявка</h2>
        <form onSubmit={submit} noValidate aria-busy={busy === 'create'}>
          <label htmlFor="object-url">Ссылка на запись сообщества</label>
          <input id="object-url" ref={urlInput} type="url" required autoComplete="url"
            aria-invalid={error?.field === 'url'} aria-describedby={error?.field === 'url' ? 'url-tip demo-error' : 'url-tip'}
            placeholder="https://vk.com/wall-123_456" value={url} onChange={(e) => { setUrl(e.target.value); setError(null); }}
            disabled={busy !== null} />
          <small id="url-tip">Только прямая ссылка на запись сообщества.</small>
          <label htmlFor="budget">Лимит бюджета, ₽</label>
          <input id="budget" ref={budgetInput} type="text" inputMode="decimal" required autoComplete="off"
            aria-invalid={error?.field === 'budget'} aria-describedby={error?.field === 'budget' ? 'budget-tip demo-error' : 'budget-tip'}
            placeholder="1000" value={budget} onChange={(e) => { setBudget(e.target.value); setError(null); }}
            disabled={busy !== null} />
          <small id="budget-tip">От 100 до 100 000 ₽. Это тестовая сумма.</small>
          {error && <p className="error" id="demo-error" role="alert">{error.message}</p>}
          <button type="submit" disabled={busy !== null}>{busy === 'create' ? 'Отправляем…' : 'Создать тестовую заявку'}</button>
        </form>
      </section>
      <section className="card summary" aria-labelledby="status-heading">
        <h2 id="status-heading">Статус заявки</h2>
        <div aria-live="polite">
          {record ? <>
            <span className="tag">{statuses[record.status] ?? record.status}</span>
            <dl>
              <dt>Номер</dt><dd className="identifier">{record.id}</dd>
              <dt>Запись</dt><dd className="identifier">{record.canonical_post_id}</dd>
              <dt>Лимит бюджета</dt><dd>{formatMoney.format(record.budget_minor / 100)}</dd>
            </dl>
          </> : <p className="empty">Номер и статус появятся здесь после отправки формы.</p>}
        </div>
        {record && <button className="secondary" type="button" onClick={refresh} disabled={busy !== null}>
          {busy === 'read' ? 'Обновляем…' : 'Обновить статус'}
        </button>}
      </section>
    </div>
  </main>;
}

createRoot(document.getElementById('root')!).render(<App />);
