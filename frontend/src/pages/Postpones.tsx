import { useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../api'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { PostponeDetailsView } from './student/PostponeFields'
import { Empty, Loading, PageHead, ReasonBox, useAct, useOnce } from '../ui'

const X = T.postponements

export default function Postpones() {
  const act = useAct()
  const { data, error, reload } = useApi<any[]>('/postpone')
  const [rej, setRej] = useState<number | null>(null)
  const [busy, once] = useOnce()
  // מחזירה הצלחה, כדי שתיבת הנימוק תיסגר רק אחרי שהדחייה נשמרה (FIX67). נעולה בזמן שליחה
  const decide = async (id: number, approve: boolean, note?: string) => !!(await once(async () => {
    const ok = !!(await act(() => post(`/postpone/${id}/decide`, { approve, note }), approve ? X.approved : X.rejected))
    if (ok) reload()
    return ok
  }))
  return (
    <div>
      <PageHead title={X.staffTitle} sub={X.staffSub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.staffEmpty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>{X.staffCols.student}</th><th>{X.staffCols.exam}</th><th>{X.staffCols.reason}</th><th>{X.staffCols.status}</th><th /></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.id}>
                <td>{r.student}{r.urgent && r.status === 'pending' && <div><span className="tag bad">{X.urgent}</span></div>}{r.by_secretary && <div className="faint">{X.byStaff}</div>}</td>
                <td><Link to={`/events/${r.event_id}`}>{r.event}</Link><div className="faint num"><HDate d={r.event_date} /></div></td>
                <td>{r.reason}{r.reason_text && <div className="faint">{r.reason_text}</div>}<PostponeDetailsView details={r.details} note={r.note} /></td>
                <td><span className={'tag ' + (r.status === 'approved' ? 'ok' : r.status === 'pending' ? 'mark' : '')}>{r.status_label || r.status}</span>{r.decision_note && <div className="faint">{r.decision_note}</div>}</td>
                <td style={{ whiteSpace: 'nowrap' }}>{r.status === 'pending' && r.can_decide === false && (
                  // מזכירה (R2, #241): רק אישור, ורק אם מרכזת המקצוע התירה
                  r.secretary_can_approve && <button className="btn sm primary" disabled={busy} onClick={() => decide(r.id, true)}>{T.onBehalf.approve}</button>
                )}{r.status === 'pending' && r.can_decide !== false && (rej === r.id ? (
                  <ReasonBox label={X.rejectReason} danger sendText={X.reject} onCancel={() => setRej(null)} onSend={async (t) => { if (await decide(r.id, false, t)) setRej(null) }} />
                ) : (
                  <><button className="btn sm primary" disabled={busy} onClick={() => decide(r.id, true)}>{X.approve}</button>{' '}<button className="btn sm" onClick={() => setRej(r.id)}>{X.reject}</button></>
                ))}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
