import { useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../api'
import { short } from '../dates'
import { useAuth } from '../auth'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead, ReasonBox, useAct } from '../ui'

export default function Postpones() {
  const act = useAct()
  const { data, error, reload } = useApi<any[]>('/postpone')
  const [rej, setRej] = useState<number | null>(null)
  const { has } = useAuth()
  // תפקיד-על (#201): מחליטה במקום המרכזת רק בדחוף או באיחור (super_may_decide), תמיד עם סיבה
  const superMode = has('super_role') && !has('coordinator')
  const [superFor, setSuperFor] = useState<{ id: number; approve: boolean } | null>(null)
  const decide = async (id: number, approve: boolean, note?: string) => {
    if (await act(() => post(`/postpone/${id}/decide`, { approve, note }), approve ? 'אושר' : 'נדחה')) reload()
  }
  const L: Record<string, string> = { pending: 'ממתינה', approved: 'אושרה', rejected: 'נדחתה', cancelled: 'בוטלה' }
  return (
    <div>
      <PageHead title="בקשות דחייה" sub="בקשה לא פגה. אם המבחן כבר עבר, אישור נחשב היעדרות מאושרת" />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין בקשות</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>תלמידה</th><th>מבחן</th><th>עילה</th><th>מצב</th><th /></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.id}>
                <td>{r.student}{r.by_secretary && <div className="faint">הוגשה על ידי המזכירות</div>}</td>
                <td><Link to={`/events/${r.event_id}`}>{r.event}</Link><div className="faint num">{short(r.event_date)}</div></td>
                <td>{r.reason}{r.reason_text && <div className="faint">{r.reason_text}</div>}</td>
                <td><span className={'tag ' + (r.status === 'approved' ? 'ok' : r.status === 'pending' ? 'mark' : '')}>{L[r.status] || r.status}</span>{r.decision_note && <div className="faint">{r.decision_note}</div>}</td>
                <td style={{ whiteSpace: 'nowrap' }}>{r.status === 'pending' && superMode ? (!r.super_may_decide ? <span className="faint">{T.makeups.superWait}</span> : superFor && superFor.id === r.id ? (
                  <ReasonBox label={T.makeups.superReason} danger={!superFor.approve} sendText={superFor.approve ? 'אישור' : 'דחייה'} onCancel={() => setSuperFor(null)} onSend={(t) => { const approve = superFor.approve; setSuperFor(null); decide(r.id, approve, t) }} />
                ) : (
                  <><button className="btn sm primary" onClick={() => setSuperFor({ id: r.id, approve: true })}>אישור</button>{' '}<button className="btn sm" onClick={() => setSuperFor({ id: r.id, approve: false })}>דחייה</button></>
                )) : r.status === 'pending' && (rej === r.id ? (
                  <ReasonBox label="סיבה (חובה)" danger sendText="דחייה" onCancel={() => setRej(null)} onSend={(t) => { setRej(null); decide(r.id, false, t) }} />
                ) : (
                  <><button className="btn sm primary" onClick={() => decide(r.id, true)}>אישור</button>{' '}<button className="btn sm" onClick={() => setRej(r.id)}>דחייה</button></>
                ))}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
