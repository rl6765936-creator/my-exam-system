import { useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../api'
import { Chip, DefList, STAFF_PAGE_SIZE, StaffEmpty, StaffHead, StaffPanel, StaffPipeline, StaffRow, usePaged } from '../components/StaffUI'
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

/** תפקיד-על (R1 #201): כל הבקשות שממתינות למרכזות, ואישור או דחייה במקומן עם סיבה חובה. הכללים נאכפים בשרת.
 *  STAFF-secretary: תיבה. הסיבה נכתבת בתוך הפירוט (בלי חלונית). */
export default function SuperRequests() {
  const X = T.superRole
  const S = T.staffSecretary.super
  const act = useAct()
  const toast = useToast()
  const { data, error, reload } = useApi<SuperRequest[]>('/super/requests')
  const [filter, setFilter] = useState<'all' | 'decide'>('all')
  const [only, setOnly] = useState<'' | 'urgent' | 'late'>('')
  const [selKey, setSelKey] = useState<string | null>(null)
  const [busy, once] = useOnce()
  // מה שאפשר להחליט עליו קודם
  const sorted = [...(data ?? [])].sort((a, b) => Number(b.can_decide) - Number(a.can_decide))
  const decidable = sorted.filter((r) => r.can_decide)
  const base = filter === 'decide' ? decidable : sorted
  const shown = only === 'urgent' ? base.filter((r) => r.urgent) : only === 'late' ? base.filter((r) => r.late) : base
  const sel = shown.find((r) => keyOf(r) === selKey) ?? null
  const paged = usePaged(shown, STAFF_PAGE_SIZE, filter + only)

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

  if (!data) return <Loading error={error} />
  const urgent = data.filter((r) => r.urgent).length
  const late = data.filter((r) => r.late).length
  const head = <StaffHead title={X.title} sub={decidable.length ? S.waiting(decidable.length) : data.length ? S.waitingNone : X.sub} />
  if (!data.length) {
    return (
      <div className="sx-page">
        {head}
        <StaffEmpty title={X.empty} />
      </div>
    )
  }
  if (sel && selKey) {
    return (
      <div className="sx-page">
        <button type="button" className="st-link sx-back" onClick={() => setSelKey(null)}>‹ {S.back}</button>
        <Detail key={keyOf(sel)} r={sel} busy={busy} onDecide={(approve, reason) => decide(sel, approve, reason)} />
      </div>
    )
  }
  return (
    <div className="sx-page">
      {head}
      <StaffPipeline label={S.pipelineLabel} active={only || filter} steps={[
        { key: 'all', label: S.filterAll, count: data.length, hint: T.pipeHints.super.all },
        { key: 'decide', label: S.stepDecide, count: decidable.length, hint: T.pipeHints.super.decide },
        { key: 'urgent', label: S.stepUrgent, count: urgent, hint: T.pipeHints.super.urgent },
        { key: 'late', label: S.stepLate, count: late, hint: T.pipeHints.super.late },
      ]} onStep={(k) => { if (k === 'urgent' || k === 'late') { setFilter('all'); setOnly(k) } else { setFilter(k as 'all' | 'decide'); setOnly('') } }} />
      <StaffPanel label={S.listLabel} activeTab={filter} onTab={(k) => { setFilter(k as typeof filter); setOnly('') }} pager={paged.pager}
        tabs={[{ key: 'all', label: S.filterAll, count: data.length }, { key: 'decide', label: S.filterDecide, count: decidable.length, hot: urgent > 0 }]}
        empty={<div className="st-panel-empty">{S.emptyDecide}</div>}>
        {paged.pageItems.length > 0 ? paged.pageItems.map((r, i) => (
          <div key={keyOf(r)} data-testid={`sr-item-${keyOf(r)}`}>
            <StaffRow name={r.title} sub={r.subtitle} avatar={r.title.trim().charAt(0)} avatarIdx={i} hot={r.can_decide && i === 0}
              chips={<><Chip>{S.types[r.type] ?? r.type}</Chip>{r.urgent && <Chip tone="red">{X.urgent}</Chip>}{r.late && <Chip tone="yellow">{X.late}</Chip>}</>}
              onOpen={() => setSelKey(keyOf(r))} label={`${S.open}: ${r.title}`} />
          </div>
        )) : null}
      </StaffPanel>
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
