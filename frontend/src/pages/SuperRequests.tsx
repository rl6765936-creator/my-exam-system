import { useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../api'
import { Chip, DefList, Dot, StaffEmpty, type Tone } from '../components/StaffUI'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Loading, useAct, useOnce, useToast } from '../ui'
import '../design-staff-secretary.css'

export type SuperRequest = {
  type: 'approval' | 'postpone' | 'eligibility' | 'makeup_change'
  id: number
  title: string
  subtitle: string
  urgent: boolean
  late: boolean
  can_decide: boolean
  coordinators: string[]
  link: string | null
}

type DecideOut = components['schemas']['DecideOut']

const keyOf = (r: SuperRequest) => `${r.type}-${r.id}`
const dotTone = (r: SuperRequest): Tone => (r.urgent ? 'red' : r.late ? 'yellow' : r.can_decide ? 'yellow' : 'gray')

/** תפקיד-על (R1 #201): כל הבקשות שממתינות למרכזות, ואישור או דחייה במקומן עם סיבה חובה. הכללים נאכפים בשרת.
 *  STAFF-secretary: תיבה. הסיבה נכתבת בתוך הפירוט (בלי חלונית). */
export default function SuperRequests() {
  const X = T.superRole
  const S = T.staffSecretary.super
  const act = useAct()
  const toast = useToast()
  const { data, error, reload } = useApi<SuperRequest[]>('/super/requests')
  const [filter, setFilter] = useState<'all' | 'decide'>('all')
  const [selKey, setSelKey] = useState<string | null>(null)
  const [busy, once] = useOnce()
  if (!data) return <Loading error={error} />

  // מה שאפשר להחליט עליו קודם
  const sorted = [...data].sort((a, b) => Number(b.can_decide) - Number(a.can_decide))
  const decidable = sorted.filter((r) => r.can_decide)
  const shown = filter === 'decide' ? decidable : sorted
  const sel = shown.find((r) => keyOf(r) === selKey) ?? shown[0] ?? null

  const decide = (r: SuperRequest, approve: boolean, reason: string) => once(async () => {
    const next = shown[shown.findIndex((x) => keyOf(x) === keyOf(r)) + 1] ?? null
    const res = await act(() => post<DecideOut>('/super/requests/decide', { type: r.type, id: r.id, approve, reason }))
    if (res) {
      // cancelled: הבדיקה החוזרת מצאה שהמצב השתנה, והבקשה בוטלה במקום לאשר (החלטה 1001)
      if (res.status === 'cancelled') toast(X.cancelled(res.reason ?? null), true)
      else toast(res.status === 'approved' ? X.approved : X.rejected)
      setSelKey(next ? keyOf(next) : null)
      reload()
    }
  })

  const head = (
    <div className="st-list-head">
      <h1>{X.title}</h1>
      <p className="st-sub">{decidable.length ? S.waiting(decidable.length) : data.length ? S.waitingNone : X.sub}</p>
    </div>
  )
  if (!data.length) {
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
          {tab('all', S.filterAll, data.length)}
          {tab('decide', S.filterDecide, decidable.length)}
        </div>
        {!shown.length && <div className="st-list-empty">{S.emptyDecide}</div>}
        <ul className="st-items">
          {shown.map((r) => (
            <li key={keyOf(r)}>
              <button type="button" className={'st-item' + (sel && keyOf(sel) === keyOf(r) ? ' st-item-on' : '')} aria-current={sel && keyOf(sel) === keyOf(r) ? 'true' : undefined}
                data-testid={`sr-item-${keyOf(r)}`} onClick={() => setSelKey(keyOf(r))}>
                <span>
                  <span className="st-item-name">{r.title}</span>
                  <span className="st-item-sub">{r.subtitle}</span>
                  <span className="st-item-chips">
                    <Chip>{S.types[r.type] ?? r.type}</Chip>
                    {r.urgent && <Chip tone="red">{X.urgent}</Chip>}
                    {r.late && <Chip tone="yellow">{X.late}</Chip>}
                  </span>
                </span>
                <Dot tone={dotTone(r)} />
              </button>
            </li>
          ))}
        </ul>
        <p className="st-list-foot">{X.sub}</p>
      </section>
      <section className="st-detail" aria-live="polite">
        {sel
          ? <Detail key={keyOf(sel)} r={sel} busy={busy} onDecide={(approve, reason) => decide(sel, approve, reason)} />
          : <StaffEmpty title={X.empty} />}
      </section>
    </div>
  )
}

function Detail({ r, busy, onDecide }: { r: SuperRequest; busy: boolean; onDecide: (approve: boolean, reason: string) => void }) {
  const X = T.superRole
  const S = T.staffSecretary.super
  const [mode, setMode] = useState<'approve' | 'reject' | null>(null)
  const [reason, setReason] = useState('')
  const approve = mode === 'approve'
  return (
    <>
      <h2 className="st-detail-title">{r.title}</h2>
      <div className="st-detail-sub">{r.subtitle}</div>
      <DefList rows={[
        [S.rowType, S.types[r.type] ?? r.type],
        [S.rowWaiting, r.coordinators.length ? r.coordinators.join(', ') : X.noCoordinator],
        [S.rowState, (r.urgent || r.late) ? <span className="st-status-line">{r.urgent && <Chip tone="red">{X.urgent}</Chip>}{r.late && <Chip tone="yellow">{X.late}</Chip>}</span> : null],
      ]} />
      {r.link && <p className="sx-detail-link"><Link to={r.link} className="st-link">{X.details} ›</Link></p>}
      {!r.can_decide && <div className="st-notice">{r.urgent || r.late ? X.own : X.notYet}</div>}
      {r.can_decide && !mode && (
        <div className="st-actions">
          <button type="button" className="st-btn st-btn-primary" onClick={() => setMode('approve')}>{X.approve}</button>
          <button type="button" className="st-btn" onClick={() => setMode('reject')}>{X.reject}</button>
        </div>
      )}
      {r.can_decide && mode && (
        <div className="sx-reason-box">
          <label className="st-label" htmlFor={`sr-reason-${r.type}-${r.id}`}>{X.reason}</label>
          <textarea id={`sr-reason-${r.type}-${r.id}`} className="st-textarea" value={reason} autoFocus onChange={(e) => setReason(e.target.value)} />
          <p className="st-sub">{X.reasonHint}</p>
          <div className="st-actions">
            <button type="button" className={'st-btn ' + (approve ? 'st-btn-primary' : 'st-btn-danger')} disabled={busy || !reason.trim()} onClick={() => onDecide(approve, reason)}>
              {approve ? X.confirmApprove : X.confirmReject}
            </button>
            <button type="button" className="st-btn" disabled={busy} onClick={() => { setMode(null); setReason('') }}>{S.back}</button>
          </div>
        </div>
      )}
    </>
  )
}
