import { useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../api'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Field, Loading, Modal, PageHead, useAct, useOnce, useToast } from '../ui'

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

/** תפקיד-על (R1 #201): כל הבקשות שממתינות למרכזות, ואישור או דחייה במקומן עם סיבה חובה. הכללים נאכפים בשרת. */
export default function SuperRequests() {
  const X = T.superRole
  const act = useAct()
  const toast = useToast()
  const { data, error, reload } = useApi<SuperRequest[]>('/super/requests')
  const [open, setOpen] = useState<(SuperRequest & { approve: boolean }) | null>(null)
  const [reason, setReason] = useState('')
  const [busy, once] = useOnce()
  const close = () => { setOpen(null); setReason('') }
  const decide = () => once(async () => {
    if (!open) return
    const r = await act(() => post<DecideOut>('/super/requests/decide', { type: open.type, id: open.id, approve: open.approve, reason }))
    if (r) {
      // cancelled: הבדיקה החוזרת מצאה שהמצב השתנה, והבקשה בוטלה במקום לאשר (החלטה 1001)
      if (r.status === 'cancelled') toast(X.cancelled(r.reason ?? null), true)
      else toast(r.status === 'approved' ? X.approved : X.rejected)
      close()
      reload()
    }
  })
  return (
    <div className="stack">
      <PageHead title={X.title} sub={X.sub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.empty}</Empty> : data.map((r) => (
        <div key={`${r.type}-${r.id}`} className="card row wrap">
          <div className="grow">
            <b>{r.title}</b>
            <div className="muted">{r.subtitle}</div>
            <div className="faint">{r.coordinators.length ? X.waitingFor(r.coordinators.join(', ')) : X.noCoordinator}</div>
          </div>
          {r.urgent && <span className="tag bad">{X.urgent}</span>}
          {r.late && <span className="tag mark">{X.late}</span>}
          {r.link && <Link to={r.link}>{X.details}</Link>}
          {r.can_decide
            ? (
              <>
                <button className="btn primary" onClick={() => setOpen({ ...r, approve: true })}>{X.approve}</button>
                <button className="btn" onClick={() => setOpen({ ...r, approve: false })}>{X.reject}</button>
              </>
            )
            : <span className="faint">{r.urgent || r.late ? X.own : X.notYet}</span>}
        </div>
      ))}
      {open && (
        <Modal title={open.approve ? X.confirmApprove : X.confirmReject} onClose={close}>
          <div className="stack">
            <div><b>{open.title}</b><div className="muted">{open.subtitle}</div></div>
            <Field label={X.reason}><textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            <div className="faint">{X.reasonHint}</div>
            <button className="btn primary" disabled={busy || !reason.trim()} onClick={decide}>{open.approve ? X.confirmApprove : X.confirmReject}</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
