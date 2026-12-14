import { useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { checkDraft, type Draft, type Validation } from './payload.ts';
import './style.css';

const initial: Draft = {
  workspaceId: '', objectUrl: '', rubles: '', start: '', end: '', authorityConfirmed: false, comment: '',
};
const money = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB' });

function App() {
  const [values, setValues] = useState(initial);
  const [result, setResult] = useState<Validation | null>(null);
  const fields = result && !result.ok ? result.fields : {};
  const change = <K extends keyof Draft,>(key: K, value: Draft[K]) => {
    setValues(current => ({ ...current, [key]: value }));
    setResult(null);
  };
  function validate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const check = checkDraft(values);
    setResult(check);
    if (!check.ok) {
      const first = Object.keys(check.fields)[0];
      if (first) document.getElementById(first)?.focus();
    }
  }

  return <div className="shell">
    <header>
      <p className="brand">Кабинет продвижения</p>
      <h1>Черновик продвижения записи</h1>
      <p>Официальная реклама ВКонтакте. Подготовьте данные тестовой заявки.</p>
    </header>
    <aside><b>Локальная проверка</b> · Данные не отправляются и не сохраняются после закрытия страницы. Используйте синтетические данные.</aside>
    <section aria-labelledby="request-heading">
      <h2 id="request-heading">Параметры заявки</h2>
      <form noValidate onSubmit={validate}>
        <label htmlFor="workspaceId">ID тестового пространства</label>
        <input id="workspaceId" autoComplete="off" placeholder="UUID" required
          aria-invalid={Boolean(fields.workspaceId)} aria-describedby={fields.workspaceId ? 'error-workspaceId' : undefined}
          value={values.workspaceId} onChange={event => change('workspaceId', event.target.value)} />
        {fields.workspaceId && <p className="error" id="error-workspaceId">{fields.workspaceId}</p>}
        <label htmlFor="objectUrl">Ссылка на запись сообщества</label>
        <input id="objectUrl" type="url" required placeholder="https://vk.com/wall-123_456"
          aria-invalid={Boolean(fields.objectUrl)} aria-describedby={fields.objectUrl ? 'error-objectUrl' : undefined}
          value={values.objectUrl} onChange={event => change('objectUrl', event.target.value)} />
        {fields.objectUrl && <p className="error" id="error-objectUrl">{fields.objectUrl}</p>}
        <label htmlFor="rubles">Лимит рекламного бюджета, ₽</label>
        <input id="rubles" inputMode="decimal" required placeholder="1000"
          aria-invalid={Boolean(fields.rubles)} aria-describedby={fields.rubles ? 'error-rubles' : undefined}
          value={values.rubles} onChange={event => change('rubles', event.target.value)} />
        {fields.rubles && <p className="error" id="error-rubles">{fields.rubles}</p>}
        <div className="dates">
          <div>
            <label htmlFor="start">Начало периода (МСК)</label>
            <input id="start" type="date" required aria-invalid={Boolean(fields.start)}
              aria-describedby={fields.start ? 'error-start' : undefined}
              value={values.start} onChange={event => change('start', event.target.value)} />
            {fields.start && <p className="error" id="error-start">{fields.start}</p>}
          </div>
          <div>
            <label htmlFor="end">Конец периода включительно (МСК)</label>
            <input id="end" type="date" required aria-invalid={Boolean(fields.end)}
              aria-describedby={fields.end ? 'error-end' : undefined}
              value={values.end} onChange={event => change('end', event.target.value)} />
            {fields.end && <p className="error" id="error-end">{fields.end}</p>}
          </div>
        </div>
        <label htmlFor="comment">Комментарий <span>(необязательно)</span></label>
        <textarea id="comment" rows={3} maxLength={500}
          aria-invalid={Boolean(fields.comment)} aria-describedby={fields.comment ? 'error-comment' : undefined}
          value={values.comment} onChange={event => change('comment', event.target.value)} />
        {fields.comment && <p className="error" id="error-comment">{fields.comment}</p>}
        <label className="checkbox" htmlFor="authorityConfirmed">
          <input id="authorityConfirmed" type="checkbox" required checked={values.authorityConfirmed}
            aria-invalid={Boolean(fields.authorityConfirmed)}
            aria-describedby={fields.authorityConfirmed ? 'error-authorityConfirmed' : undefined}
            onChange={event => change('authorityConfirmed', event.target.checked)} />
          Подтверждаю полномочия для тестового примера
        </label>
        {fields.authorityConfirmed && <p className="error" id="error-authorityConfirmed">{fields.authorityConfirmed}</p>}
        <button type="submit">Проверить черновик</button>
        <div aria-live="polite">
          {result?.ok && <p className="result">Формат проверен. Бюджет: <b>{money.format(result.draft.budgetMinor / 100)}</b>.
            Заявка не создана; серверная проверка прав и лимитов не выполнялась.</p>}
        </div>
      </form>
    </section>
  </div>;
}

const root = document.getElementById('root');
if (root) createRoot(root).render(<App />);
