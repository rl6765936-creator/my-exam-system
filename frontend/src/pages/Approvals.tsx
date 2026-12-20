// בקשות אישור על התנגשות (E4, #154): דף בקשה – מאשרות וטלפונים, אישור או דחייה עם נימוק, וביטול על ידי המבקשת.
// ורשימה: "ממתינות לאישור שלי" ו"בקשות ששלחתי". ההרשאות נאכפות בשרת (routers/approvals.py).
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { post } from '../api'
import { useAuth } from '../auth'
import { dateTime, long, short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, Phone, ReasonBox, useAct } from '../ui'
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
  can_vote: boolean; can_cancel: boolean; approve_only?: boolean; by_super_role?: boolean
}

export function statusTag(r: Pick<ApprovalRequestView, 'status' | 'urgent'>): string {
  if (r.status === 'approved') return 'tag ok'
  if (r.status === 'pending') return r.urgent ? 'tag bad' : 'tag mark'
  return 'tag'
}

export function voteText(v: Pick<ApprovalVote, 'decision'>): string {
  return v.decision === 'approved' ? T.approvals.approved : v.decision === 'rejected' ? T.approvals.rejected : T.approvals.waiting
}

// "מייל על בקשת אישור רגילה" במסך /settings (ט18, החלטה 507): אב הטיפוס שמר "now" – זה "מיד".
// בלי בחירה – רק בסיכום היומי (בקשה דחופה מגיעה תמיד במייל מיד)
export function approvalEmailValue(v: unknown): 'immediate' | 'digest' {
  return v === 'immediate' || v === 'now' ? 'immediate' : 'digest'
}

export function ApprovalPage() {
  const { id } = useParams()
  const act = useAct()
  const { data: r, error, reload } = useApi<ApprovalRequestView>(`/approvals/${id}`)
  const [rejecting, setRejecting] = useState(false)
  const [superDecision, setSuperDecision] = useState<'approved' | 'rejected' | null>(null)
  if (!r) return <Loading error={error} />
  const vote = async (decision: 'approved' | 'rejected', note?: string) => {
    if (await act(() => post(`/approvals/${r.id}/vote`, { decision, note }), decision === 'approved' ? T.approvals.approvedToast : T.approvals.rejectedToast)) {
      setRejecting(false)
      setSuperDecision(null)
      reload()
    }
  }
  const cancel = async () => { if (await act(() => post(`/approvals/${r.id}/cancel`), T.approvals.cancelledToast)) reload() }
  return (
    <div className="stack">
      <PageHead
        title={`${T.approvals.requestFor} ${r.kind_label}: ${r.event.title}`}
        sub={<span className="row wrap" style={{ gap: 8 }}>
          <span className={statusTag(r)}>{r.status_label}</span>
          <span>{T.approvals.requester} {r.requester.name}</span>
          <span>· {T.approvals.target} {long(r.target_date)}</span>
          {r.status === 'pending' && <span>· {T.approvals.due} {dateTime(r.due_at)}</span>}
        </span>}
      >
        <Link className="btn" to={`/events/${r.event.id}`}>{T.approvals.toEvent}</Link>
        {r.can_cancel && <button className="btn" onClick={cancel}>{T.approvals.cancel}</button>}
      </PageHead>
      {r.close_reason && <div className="note">{r.close_reason}</div>}
      {r.reason && <div className="faint">{T.approvals.reason} {r.reason}</div>}
      <div className="card stack-sm">
        <h3>{T.approvals.approvers}</h3>
        {r.approvers.map((a) => (
          <div key={a.user_id} className="row wrap" style={{ fontSize: 16 }}>
            <span>{a.name}{a.substitute ? ` (${T.approvals.substitute} ${a.substitute})` : ''}:</span>
            <b>{voteText(a)}</b>
            {a.decided_by && <span className="tag">{T.approvals.decidedBy(a.decided_by)}</span>}
            {a.note && <span className="faint">"{a.note}"</span>}
            <Phone n={a.phone} />
          </div>
        ))}
      </div>
      {r.clashes.length > 0 && (
        <div className="card stack-sm">
          <h3>{T.approvals.clashes}</h3>
          {r.clashes.map((c) => (
            <div key={c.event_id}>{c.title} · {short(c.date)} · {c.owner_name} · {c.subkind_label} · {c.count} {T.approvals.students}</div>
          ))}
        </div>
      )}
      {r.can_vote && r.approve_only && <div className="note">{T.approvals.secretaryNote}</div>}
      {r.can_vote && r.by_super_role && (
        <div className="stack-sm">
          <div className="note">{T.approvals.superNote}</div>
          {!superDecision ? (
            <div className="row wrap">
              <button className="btn primary" onClick={() => setSuperDecision('approved')}>{T.approvals.approveInstead}</button>
              <button className="btn danger" onClick={() => setSuperDecision('rejected')}>{T.approvals.reject}</button>
            </div>
          ) : (
            <ReasonBox label={T.approvals.superReason} danger={superDecision === 'rejected'}
              sendText={superDecision === 'approved' ? T.approvals.approveInstead : T.approvals.reject}
              onSend={(t) => vote(superDecision, t)} onCancel={() => setSuperDecision(null)} />
          )}
        </div>
      )}
      {r.can_vote && !r.by_super_role && (
        <div className="row wrap">
          <button className="btn primary" onClick={() => vote('approved')}>{r.approve_only ? T.approvals.approveInstead : T.approvals.approve}</button>
          {!rejecting && !r.approve_only && <button className="btn danger" onClick={() => setRejecting(true)}>{T.approvals.reject}</button>}
          {rejecting && <ReasonBox label={T.approvals.rejectReason} danger sendText={T.approvals.reject} onSend={(t) => vote('rejected', t)} onCancel={() => setRejecting(false)} />}
        </div>
      )}
    </div>
  )
}

function RequestRow({ r }: { r: ApprovalRequestView }) {
  return (
    <div className="card flat row spread wrap">
      <span><Link to={`/approvals/${r.id}`}><b>{r.kind_label}: {r.event.title}</b></Link> · {short(r.target_date)} · {r.requester.name}</span>
      <span className="row" style={{ gap: 8 }}>
        <span className={statusTag(r)}>{r.status_label}</span>
        {r.status === 'pending' && <span className="faint">{T.approvals.due} {dateTime(r.due_at)}</span>}
      </span>
    </div>
  )
}

export function ApprovalsList() {
  const { has } = useAuth()
  const canPending = has('coordinator') || has('secretary') || has('super_role')
  const pending = useApi<ApprovalRequestView[]>(canPending ? '/approvals/pending' : null)
  const canSend = has('coordinator') || has('secretary')
  const mine = useApi<ApprovalRequestView[]>(canSend ? '/approvals/mine' : null)
  return (
    <div className="stack">
      <PageHead title={T.approvals.title} />
      {canPending && (
        <div className="stack-sm">
          <h2>{has('coordinator') ? T.approvals.pendingForMe : has('super_role') ? T.approvals.superTitle : T.approvals.overdueTitle}</h2>
          {!has('coordinator') && <div className="faint">{has('super_role') ? T.approvals.superNote : T.approvals.overdueSub}</div>}
          {!pending.data ? <Loading error={pending.error} /> : pending.data.length ? pending.data.map((r) => <RequestRow key={r.id} r={r} />) : <Empty>{has('coordinator') ? T.approvals.nonePending : T.approvals.noneOverdue}</Empty>}
        </div>
      )}
      {canSend && (
        <div className="stack-sm">
          <h2>{T.approvals.sent}</h2>
          {!mine.data ? <Loading error={mine.error} /> : mine.data.length ? mine.data.map((r) => <RequestRow key={r.id} r={r} />) : <Empty>{T.approvals.noneSent}</Empty>}
        </div>
      )}
    </div>
  )
}
