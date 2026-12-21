// בקשות אישור על התנגשות (E4, #154): דף בקשה – מאשרות וטלפונים, אישור או דחייה עם נימוק, וביטול על ידי המבקשת.
// ורשימה: "ממתינות לאישור שלי" ו"בקשות ששלחתי". ההרשאות נאכפות בשרת (routers/approvals.py).
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { post } from '../api'
import { useAuth } from '../auth'
import { short } from '../dates'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { ChainSummary } from '../components/ChainOptions'
import { type ChainRequestView, type KodeshMakeup, kodeshNote } from '../chain'
import { Chip, Dot, STAFF_PAGE_SIZE, StaffHead, StaffPanel, StaffPipeline, StaffRow, usePaged, type PanelTab, type Tone } from '../components/StaffUI'
import { Loading, Phone, ReasonBox, useAct, useOnce } from '../ui'
import '../design-staff-secretary.css'
import { T } from '../texts'

export type ApprovalVote = {
  user_id: number; name: string; phone?: string | null; own_phone?: string | null; substitute?: string | null
  substitute_phone?: string | null; decision?: 'approved' | 'rejected' | null; note?: string | null; decided_at?: string | null
  decided_by?: string | null
}
export type ApprovalRequestView = {
  id: number; kind: string; kind_label: string; status: string; status_label: string; urgent: boolean
  created_at: string; due_at: string; closed_at?: string | null; close_reason?: string | null; reason?: string | null
  target_date: string; event: { id: number; title: string; date: string; time: string; status: string }
  requester: { id: number; name: string; phone?: string | null }; approvers: ApprovalVote[]
  clashes: { event_id: number; title: string; date: string; owner_name: string; count: number; subkind_label: string }[]
  can_vote: boolean; can_cancel: boolean; approve_only?: boolean
  // מזכירה: בשם אילו מרכזות האישור חל. השאר מאשרות בעצמן (ט890, החלטה 1350)
  secretary_on_behalf?: string[]
  chain?: ChainRequestView | null
  kodesh_makeups?: KodeshMakeup[]  // FIX69: הזזה רגילה ליום של מבחן קודש
}

export function statusTone(r: Pick<ApprovalRequestView, 'status' | 'urgent'>): Tone {
  if (r.status === 'approved') return 'green'
  if (r.status === 'pending') return r.urgent ? 'red' : 'yellow'
  return 'gray'
}

export function voteText(v: Pick<ApprovalVote, 'decision'>): string {
  return v.decision === 'approved' ? T.approvals.approved : v.decision === 'rejected' ? T.approvals.rejected : T.approvals.waiting
}

// "מייל על בקשת אישור רגילה" במסך /settings (ט18, החלטה 507): אב הטיפוס שמר "now" – זה "מיד".
// בלי בחירה – רק בסיכום היומי (בקשה דחופה מגיעה תמיד במייל מיד)
export function approvalEmailValue(v: unknown): 'immediate' | 'digest' {
  return v === 'immediate' || v === 'now' ? 'immediate' : 'digest'
}

const S = T.staffSecretary.approvals

/** פירוט בקשה: משותף לדף הבקשה (variant page) ולחלונית התיבה (variant pane). ההרשאות נאכפות בשרת */
function ApprovalDetail({ id, variant, onChanged }: { id: number | string; variant: 'page' | 'pane'; onChanged?: () => void }) {
  const act = useAct()
  const { data: r, error, reload } = useApi<ApprovalRequestView>(`/approvals/${id}`)
  const [rejecting, setRejecting] = useState(false)
  const [busy, once] = useOnce()
  if (!r) return <Loading error={error} />
  const vote = async (decision: 'approved' | 'rejected', note?: string) => once(async () => {
    if (await act(() => post(`/approvals/${r.id}/vote`, { decision, note }), decision === 'approved' ? T.approvals.approvedToast : T.approvals.rejectedToast)) {
      setRejecting(false)
      await reload() // הכפתורים נעולים עד שהמסך מציג את המצב החדש
      onChanged?.()
    }
  })
  const cancel = () => once(async () => { if (await act(() => post(`/approvals/${r.id}/cancel`), T.approvals.cancelledToast)) { await reload(); onChanged?.() } })
  const title = `${T.approvals.requestFor} ${r.kind_label}: ${r.event.title}`
  const meta = (
    <span className="st-status-line">
      <Chip tone={statusTone(r)}>{r.status_label}</Chip>
      <span>{T.approvals.requester} {r.requester.name}</span>
      <span>· {T.approvals.target} <HDate d={r.target_date} long /></span>
      {r.status === 'pending' && <span>· {T.approvals.due} <HDate at={r.due_at} /></span>}
    </span>
  )
  const toolbar = (
    <>
      <Link className="st-btn st-btn-sm" to={`/events/${r.event.id}`}>{T.approvals.toEvent}</Link>
      {r.can_cancel && <button type="button" className="st-btn st-btn-sm" disabled={busy} onClick={cancel}>{T.approvals.cancel}</button>}
    </>
  )
  return (
    <div className={variant === 'page' ? 'sx-approval-page' : 'sx-approval-pane'}>
      {variant === 'page'
        ? (
          <>
            <Link to="/approvals" className="st-link sx-back">‹ {S.back}</Link>
            <StaffHead title={title} sub={meta}>{toolbar}</StaffHead>
          </>
        )
        : (
          <>
            <h2 className="st-detail-title">{title}</h2>
            <div className="st-detail-sub">{meta}</div>
            <div className="st-actions sx-toolbar">{toolbar}</div>
          </>
        )}
      {r.close_reason && <div className="st-notice">{r.close_reason}</div>}
      {r.reason && <p className="sx-reason">{T.approvals.reason} {r.reason}</p>}
      <section className="sx-block" aria-label={T.approvals.approvers}>
        <h3 className="st-section-h">{T.approvals.approvers}</h3>
        <ul className="sx-votes">
          {r.approvers.map((a) => (
            <li key={a.user_id}>
              <Dot tone={a.decision === 'approved' ? 'green' : a.decision === 'rejected' ? 'red' : 'yellow'} />
              <span className="sx-vote-name">{a.name}{a.substitute ? ` (${T.approvals.substitute} ${a.substitute})` : ''}:</span>
              <b>{voteText(a)}</b>
              {a.decided_by && <Chip tone="gray">{T.approvals.decidedBy(a.decided_by)}</Chip>}
              {a.note && <span className="sx-vote-note">"{a.note}"</span>}
              <Phone n={a.phone} />
            </li>
          ))}
        </ul>
      </section>
      {r.chain && <ChainSummary chain={r.chain} />}
      {(r.kodesh_makeups || []).map((k) => <div key={k.event_id} className="st-notice" data-testid="kodesh-makeup">{kodeshNote(k, short)}</div>)}
      {r.clashes.length > 0 && (
        <section className="sx-block" aria-label={T.approvals.clashes}>
          <h3 className="st-section-h">{T.approvals.clashes}</h3>
          <ul className="sx-clashes">
            {r.clashes.map((c) => (
              <li key={c.event_id}><b>{c.title}</b> · <HDate d={c.date} /><small>{S.clashLine(c.owner_name, c.subkind_label, c.count)}</small></li>
            ))}
          </ul>
        </section>
      )}
      {r.can_vote && r.approve_only && <div className="st-notice">{T.approvals.secretaryNote}{!!r.secretary_on_behalf?.length && <div>{T.approvals.onBehalfOf(r.secretary_on_behalf)}</div>}</div>}
      {r.can_vote && (
        <div className="st-actions">
          <button type="button" className="st-btn st-btn-primary" disabled={busy} onClick={() => vote('approved')}>{r.approve_only ? T.approvals.approveInstead : T.approvals.approve}</button>
          {!rejecting && !r.approve_only && <button type="button" className="st-btn" disabled={busy} onClick={() => setRejecting(true)}>{T.approvals.reject}</button>}
        </div>
      )}
      {r.can_vote && rejecting && <ReasonBox label={T.approvals.rejectReason} danger sendText={T.approvals.reject} onSend={(t) => vote('rejected', t)} onCancel={() => setRejecting(false)} />}
    </div>
  )
}

export function ApprovalPage() {
  const { id } = useParams()
  return (
    <div className="sx-page">
      <ApprovalDetail key={id} id={id ?? ''} variant="page" />
    </div>
  )
}

const itemName = (r: ApprovalRequestView) => `${r.kind_label}: ${r.event.title}`

/** מסך הבקשות (02): פס שלבים, ומלבן עם לשונית "ממתינות לאישור שלי" (או "שלא נענו בזמן") ו"ששלחתי". פתיחה מובילה לדף הבקשה */
export function ApprovalsList() {
  const H = T.pipeHints.approvals
  const { has } = useAuth()
  const nav = useNavigate()
  const canPending = has('coordinator') || has('secretary')
  const pending = useApi<ApprovalRequestView[]>(canPending ? '/approvals/pending' : null)
  const mine = useApi<ApprovalRequestView[]>('/approvals/mine')
  const [filter, setFilter] = useState<'pending' | 'sent'>('pending')
  const mode = canPending ? filter : 'sent'
  const err = pending.error || mine.error
  const ready = !(err || !mine.data || (canPending && !pending.data))
  const pendingRows = canPending ? pending.data ?? [] : []
  const sentRows = mine.data ?? []
  const shown = mode === 'pending' ? pendingRows : sentRows
  const paged = usePaged(shown, STAFF_PAGE_SIZE, mode)
  if (!ready) return <Loading error={err} />

  const pendingLabel = has('coordinator') ? T.approvals.pendingForMe : T.approvals.overdueTitle
  const emptyText = mode === 'pending' ? (has('coordinator') ? T.approvals.nonePending : T.approvals.noneOverdue) : T.approvals.noneSent
  const waiting = has('coordinator') ? S.waitingMine(pendingRows.length) : S.waitingOverdue(pendingRows.length)
  const urgent = pendingRows.filter((r) => r.urgent).length
  const steps = [
    ...(canPending ? [{ key: 'pending', label: pendingLabel, count: pendingRows.length, hint: H.pending }, { key: 'urgent', label: S.stepUrgent, count: urgent, hint: H.urgent }] : []),
    { key: 'sent', label: T.approvals.sent, count: sentRows.length, hint: H.sent },
    { key: 'done', label: S.stepApproved, count: sentRows.filter((r) => r.status === 'approved').length, hint: H.done },
  ]
  const tabs: PanelTab[] = [
    ...(canPending ? [{ key: 'pending', label: pendingLabel, count: pendingRows.length, hot: urgent > 0 }] : []),
    { key: 'sent', label: T.approvals.sent, count: sentRows.length },
  ]
  return (
    <div className="sx-page">
      <StaffHead title={T.approvals.title} sub={canPending ? waiting : T.approvals.sent}>
        {has('coordinator') && <Link className="st-btn st-btn-yellow" to="/events/new">{T.app.newEvent}</Link>}
      </StaffHead>
      <StaffPipeline steps={steps} active={mode} label={S.pipelineLabel} onStep={(k) => setFilter(k === 'sent' || k === 'done' ? 'sent' : 'pending')} />
      {mode === 'pending' && !has('coordinator') && <p className="sx-list-note">{T.approvals.overdueSub}</p>}
      {(mode === 'sent' || has('coordinator')) && <p className="sx-list-note">{mode === 'pending' ? T.approvals.captionPending : T.approvals.captionSent}</p>}
      <StaffPanel label={S.listLabel} tabs={tabs} activeTab={mode} onTab={(k) => setFilter(k as 'pending' | 'sent')} pager={paged.pager}
        empty={<div className="st-panel-empty">{emptyText}</div>}>
        {paged.pageItems.length > 0 ? paged.pageItems.map((r, i) => (
          <div key={r.id} data-testid={`ap-item-${r.id}`}>
            <StaffRow name={itemName(r)} avatar={r.requester.name.trim().charAt(0)} avatarIdx={i} hot={r.urgent}
              sub={<>{r.requester.name} · <HDate d={r.target_date} /></>}
              chips={<><Chip tone={statusTone(r)}>{r.status_label}</Chip>{r.status === 'pending' && <Chip tone="gray">{T.approvals.due} <HDate at={r.due_at} /></Chip>}</>}
              onOpen={() => nav(`/approvals/${r.id}`)} label={`${T.approvals.requestFor}: ${itemName(r)}`} />
          </div>
        )) : null}
      </StaffPanel>
    </div>
  )
}
