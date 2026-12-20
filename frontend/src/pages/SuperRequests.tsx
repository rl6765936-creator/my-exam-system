import { useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../api'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Field, Loading, Modal, PageHead, useAct } from '../ui'

export type SuperRequest = {
  type: 'approval' | 'postpone' | 'eligibility' | 'makeup_change'
  id: number
  title: string
  subtitle: string
  urgent: boolean
  late: boolean
  can_approve: boolean
  coordinators: string[]
  link: string | null
}

/** תפקיד-על (R1 #201): כל הבקשות שממתינות למרכזות, ואישור במקומן עם סיבה חובה. הכללים נאכפים בשרת. */
export default function SuperRequests() {
  const X = T.superRole
  const act = useAct()
  const { data, error, reload } = useApi<SuperRequest[]>('/super/requests')
  const [open, setOpen] = useState<SuperRequest | null>(null)
  const [reason, setReason] = useState('')
  const close = () => { setOpen(null); setReason('') }
  const approve = async () => {
    if (!open) return
    if (await act(() => post('/super/requests/approve', { type: open.type, id: open.id, reason }), X.done)) {
      close()
      reload()
    }
  }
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
          {r.can_approve
            ? <button className="btn primary" onClick={() => setOpen(r)}>{X.approve}</button>
            : !r.urgent && !r.late && <span className="faint">{X.notYet}</span>}
        </div>
      ))}
      {open && (
        <Modal title={X.confirm} onClose={close}>
          <div className="stack">
            <div><b>{open.title}</b><div className="muted">{open.subtitle}</div></div>
            <Field label={X.reason}><textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            <div className="faint">{X.reasonHint}</div>
            <button className="btn primary" disabled={!reason.trim()} onClick={approve}>{X.confirm}</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
