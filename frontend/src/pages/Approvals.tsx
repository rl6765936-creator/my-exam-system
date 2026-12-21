// בקשות אישור על התנגשות (E4, #154): דף בקשה – מאשרות וטלפונים, אישור או דחייה עם נימוק, וביטול על ידי המבקשת.
// ורשימה: "ממתינות לאישור שלי" ו"בקשות ששלחתי". ההרשאות נאכפות בשרת (routers/approvals.py).
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { post } from '../api'
import { useAuth } from '../auth'
import { short } from '../dates'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { ChainSummary } from '../components/ChainOptions'
import { type ChainRequestView, type KodeshMakeup, kodeshNote } from '../chain'
import { Empty, Loading, PageHead, Phone, ReasonBox, useAct, useOnce } from '../ui'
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
  const [busy, once] = useOnce()
  if (!r) return <Loading error={error} />
  const vote = async (decision: 'approved' | 'rejected', note?: string) => once(async () => {
    if (await act(() => post(`/approvals/${r.id}/vote`, { decision, note }), decision === 'approved' ? T.approvals.approvedToast : T.approvals.rejectedToast)) {
      setRejecting(false)
      await reload() // הכפתורים נעולים עד שהמסך מציג את המצב החדש
    }
  })
  const cancel = () => once(async () => { if (await act(() => post(`/approvals/${r.id}/cancel`), T.approvals.cancelledToast)) await reload() })
  return (
    <div className="stack">
      <PageHead
        title={`${T.approvals.requestFor} ${r.kind_label}: ${r.event.title}`}
        sub={<span className="row wrap" style={{ gap: 8 }}>
          <span className={statusTag(r)}>{r.status_label}</span>
          <span>{T.approvals.requester} {r.requester.name}</span>
          <span>· {T.approvals.target} <HDate d={r.target_date} long /></span>
          {r.status === 'pending' && <span>· {T.approvals.due} <HDate at={r.due_at} /></span>}
        </span>}
      >
        <Link className="btn" to={`/events/${r.event.id}`}>{T.approvals.toEvent}</Link>
        {r.can_cancel && <button className="btn" disabled={busy} onClick={cancel}>{T.approvals.cancel}</button>}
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
      {r.chain && <ChainSummary chain={r.chain} />}
      {(r.kodesh_makeups || []).map((k) => <div key={k.event_id} className="note plain" data-testid="kodesh-makeup">{kodeshNote(k, short)}</div>)}
      {r.clashes.length > 0 && (
        <div className="card stack-sm">
          <h3>{T.approvals.clashes}</h3>
          {r.clashes.map((c) => (
            <div key={c.event_id}>{c.title} · <HDate d={c.date} /> · {c.owner_name} · {c.subkind_label} · {c.count} {T.approvals.students}</div>
          ))}
        </div>
      )}
      {r.can_vote && r.approve_only && <div className="note">{T.approvals.secretaryNote}{!!r.secretary_on_behalf?.length && <div>{T.approvals.onBehalfOf(r.secretary_on_behalf)}</div>}</div>}
      {r.can_vote && (
        <div className="row wrap">
          <button className="btn primary" disabled={busy} onClick={() => vote('approved')}>{r.approve_only ? T.approvals.approveInstead : T.approvals.approve}</button>
          {!rejecting && !r.approve_only && <button className="btn danger" disabled={busy} onClick={() => setRejecting(true)}>{T.approvals.reject}</button>}
          {rejecting && <ReasonBox label={T.approvals.rejectReason} danger sendText={T.approvals.reject} onSend={(t) => vote('rejected', t)} onCancel={() => setRejecting(false)} />}
        </div>
      )}
    </div>
  )
}

function RequestRow({ r }: { r: ApprovalRequestView }) {
  return (
    <div className="card flat row spread wrap">
      <span><Link to={`/approvals/${r.id}`}><b>{r.kind_label}: {r.event.title}</b></Link> · <HDate d={r.target_date} /> · {r.requester.name}</span>
      <span className="row" style={{ gap: 8 }}>
        <span className={statusTag(r)}>{r.status_label}</span>
        {r.status === 'pending' && <span className="faint">{T.approvals.due} <HDate at={r.due_at} /></span>}
      </span>
    </div>
  )
}

export function ApprovalsList() {
  const { has } = useAuth()
  const canPending = has('coordinator') || has('secretary')
  const pending = useApi<ApprovalRequestView[]>(canPending ? '/approvals/pending' : null)
  const mine = useApi<ApprovalRequestView[]>('/approvals/mine')
  return (
    <div className="stack">
      <PageHead title={T.approvals.title} />
      {canPending && (
        <div className="stack-sm">
          <h2>{has('coordinator') ? T.approvals.pendingForMe : T.approvals.overdueTitle}</h2>
          {!has('coordinator') && <div className="faint">{T.approvals.overdueSub}</div>}
          {!pending.data ? <Loading error={pending.error} /> : pending.data.length ? pending.data.map((r) => <RequestRow key={r.id} r={r} />) : <Empty>{has('coordinator') ? T.approvals.nonePending : T.approvals.noneOverdue}</Empty>}
        </div>
      )}
      <div className="stack-sm">
        <h2>{T.approvals.sent}</h2>
        {!mine.data ? <Loading error={mine.error} /> : mine.data.length ? mine.data.map((r) => <RequestRow key={r.id} r={r} />) : <Empty>{T.approvals.noneSent}</Empty>}
      </div>
    </div>
  )
}
