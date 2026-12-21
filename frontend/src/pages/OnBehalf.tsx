// אישורים בשם מרכזת (R2, #241): מה שהמרכזות התירו למזכירה לאשר בשמן. רק אישור, בלי דחייה (ט61).
// בקשות אישור על התנגשות: /approvals. בקשות דחייה: /postpone. כאן: זכאות להשלמה ושינוי או ביטול של יום השלמה.
// STAFF-secretary: תיבה (רשימה ופירוט) באותה שפה של בקשות הדחייה
import { useState, type ReactNode } from 'react'
import { post } from '../api'
import { HDate } from '../components/HDate'
import { Chip, DefList, Dot, PagedItems, StaffEmpty } from '../components/StaffUI'
import { PostponeDetailsView } from './student/PostponeFields'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Loading, useAct, useOnce } from '../ui'
import '../design-staff-secretary.css'

const X = T.onBehalf
const S = T.staffSecretary.onBehalf

type Elig = { id: number; student: string; event: string; event_date: string; subject?: string | null; request_reason?: string | null; details?: Record<string, any> | null; note?: string | null; slot?: { date: string; time: string } | null }
type Change = { id: number; request_id: number; kind: 'change' | 'cancel'; reason: string; student: string; event: string; coordinator: string; slot: string | null; new_slot: string | null }
type Queue = { eligibility: Elig[]; changes: Change[] }

type Item = { key: string; kind: 'eligibility'; id: number; r: Elig } | { key: string; kind: 'change'; id: number; r: Change }

export default function OnBehalf() {
  const act = useAct()
  const { data, error, reload } = useApi<Queue>('/makeup-requests/on-behalf')
  const [filter, setFilter] = useState<'all' | 'eligibility' | 'change'>('all')
  const [selKey, setSelKey] = useState<string | null>(null)
  const [busy, once] = useOnce()
  if (!data) return <Loading error={error} />

  const all: Item[] = [
    ...data.eligibility.map((r): Item => ({ key: `e-${r.id}`, kind: 'eligibility', id: r.id, r })),
    ...data.changes.map((r): Item => ({ key: `c-${r.id}`, kind: 'change', id: r.id, r })),
  ]
  const shown = filter === 'all' ? all : all.filter((i) => i.kind === filter)
  const sel = shown.find((i) => i.key === selKey) ?? shown[0] ?? null
  const nextOf = (i: Item) => shown[shown.findIndex((x) => x.key === i.key) + 1] ?? shown.find((x) => x.key !== i.key) ?? null

  const approve = (i: Item) => once(async () => {
    const next = nextOf(i)
    const ok = i.kind === 'eligibility'
      ? await act(() => post('/makeup-requests/eligibility', { ids: [i.id], approve: true }), X.approved)
      : await act(() => post(`/makeup-requests/changes/${i.id}/decide`, { approve: true }), X.approved)
    if (ok) { setSelKey(next?.key ?? null); reload() }
  })

  const head = (
    <div className="st-list-head">
      <h1>{X.title}</h1>
      <p className="st-sub">{all.length ? S.waiting(all.length) : X.sub}</p>
    </div>
  )
  if (!all.length) {
    return (
      <div className="st-split">
        <div className="st-list">{head}</div>
        <div className="st-detail"><StaffEmpty title={X.empty} /></div>
      </div>
    )
  }
  const tab = (k: typeof filter, label: string, n: number) => (
    <button type="button" className={'st-filter' + (filter === k ? ' st-filter-on' : '')} aria-pressed={filter === k} onClick={() => setFilter(k)}>{label} ({n})</button>
  )
  return (
    <div className="st-split">
      <section className="st-list" aria-label={S.listLabel}>
        {head}
        <div className="st-filters" role="group" aria-label={S.listLabel}>
          {tab('all', S.filterAll, all.length)}
          {tab('eligibility', S.filterEligibility, data.eligibility.length)}
          {tab('change', S.filterChanges, data.changes.length)}
        </div>
        {!shown.length && <div className="st-list-empty">{S.emptyList}</div>}
        <PagedItems items={shown} resetKey={filter} render={(i) => (
            <li key={i.key}>
              <button type="button" className={'st-item' + (sel?.key === i.key ? ' st-item-on' : '')} aria-current={sel?.key === i.key ? 'true' : undefined}
                data-testid={`ob-item-${i.key}`} onClick={() => setSelKey(i.key)}>
                <span>
                  <span className="st-item-name">{i.r.student}</span>
                  <span className="st-item-sub">{i.r.event}</span>
                  <span className="st-item-chips"><Chip tone={i.kind === 'eligibility' ? 'blue' : 'yellow'}>{kindLabel(i)}</Chip></span>
                </span>
                <Dot tone="yellow" />
              </button>
            </li>
          )} />
        <p className="st-list-foot">{X.sub}</p>
      </section>
      <section className="st-detail" aria-live="polite">
        {sel && <Detail key={sel.key} item={sel} busy={busy} next={nextOf(sel)} onNext={setSelKey} onApprove={() => approve(sel)} />}
      </section>
    </div>
  )
}

const kindLabel = (i: Item) => (i.kind === 'eligibility' ? X.eligibility : i.r.kind === 'change' ? X.change : X.cancel)

function Detail({ item, busy, next, onNext, onApprove }: { item: Item; busy: boolean; next: Item | null; onNext: (k: string) => void; onApprove: () => void }) {
  const rows: [string, ReactNode][] = item.kind === 'eligibility'
    ? [
      [S.rowType, X.eligibility],
      [S.rowExam, <>{item.r.event}{item.r.subject && <small>{item.r.subject}</small>}<small><HDate d={item.r.event_date} /></small></>],
      [S.rowSlot, item.r.slot ? <HDate d={item.r.slot.date} long /> : null],
      [S.rowReason, <>{item.r.request_reason}<PostponeDetailsView details={item.r.details} note={item.r.note} /></>],
    ]
    : [
      [S.rowType, kindLabel(item)],
      [S.rowExam, item.r.event],
      [S.rowCoordinator, item.r.coordinator],
      [S.rowSlot, item.r.slot],
      [S.rowNewSlot, item.r.new_slot],
      [S.rowReason, item.r.reason],
    ]
  return (
    <>
      <h2 className="st-detail-title">{item.r.student}</h2>
      <div className="st-detail-sub">{item.r.event}</div>
      <DefList rows={rows} />
      <div className="st-actions">
        <button type="button" className="st-btn st-btn-primary" disabled={busy} onClick={onApprove}>{X.approve}</button>
        {next && <button type="button" className="st-btn st-push" onClick={() => onNext(next.key)}>{S.next}</button>}
      </div>
    </>
  )
}
