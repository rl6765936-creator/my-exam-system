import { Link } from 'react-router-dom'
import { post } from '../../api'
import { HDate } from '../../components/HDate'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Loading, PageHead, useAct } from '../../ui'
import '../../design-results.css'

/** הבקשות שלי (P1): כל בקשות הדחייה, עם סטטוס, נימוק הדחייה, ביטול כשהיא ממתינה והפניה להשלמה כשאושרה. */
export function StudentRequests() {
  const X = T.postponements
  const act = useAct()
  const { data, error, reload } = useApi<MyRequest[]>('/me/requests')
  const tone = (s: string) => (s === 'approved' ? 'ok' : s === 'rejected' ? 'bad' : s === 'pending' ? 'mark' : '')
  return (
    <div>
      <PageHead title={X.mineTitle} sub={X.mineSub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.mineEmpty}</Empty> : (
        <div className="t-wrap"><table className="t">
          <thead><tr><th>{X.cols.exam}</th><th>{X.cols.date}</th><th>{X.cols.reason}</th><th>{X.cols.status}</th><th><span className="sr-only">{X.cols.actions}</span></th></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.id}>
              <td id={`req-${r.id}`}>{r.event}{r.by_secretary && <div className="faint">{X.byStaff}</div>}</td>
              <td className="num"><HDate d={r.event_date} /></td>
              <td>{r.reason}{r.reason_text && <div className="faint">{r.reason_text}</div>}</td>
              <td><span className={'tag ' + tone(r.status)}>{r.status_label}</span>
                {r.decision_note && <div className="faint">{r.decision_note}</div>}
                {r.makeup_link && <div><Link to={r.makeup_link}>{X.toMakeup}</Link></div>}</td>
              <td>{r.can_cancel && <button className="btn sm" aria-describedby={`req-${r.id}`} onClick={async () => { if (await act(() => post(`/me/postpone/${r.id}/cancel`), X.cancelled)) reload() }}>{X.cancelRequest}</button>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </div>
  )
}

export type MyRequest = {
  id: number; event: string; event_date: string; reason: string; reason_text?: string | null; status: string; status_label: string
  decision_note?: string | null; by_secretary: boolean; can_cancel: boolean; makeup_link: string | null
}

type MyResult = { event_id: number; title: string; date: string; subject: string | null; status: string; result: string; locked?: boolean }

/** התוצאות שלי (056, U1): "לא עשתה מבחן" מיד אחרי הזנת הנוכחות; עברה / לא עברה – כשהוזנה רשימת מי שלא
 *  עברה. בלי ציון. מבחן שעברה – נעול, בלי פעולות. */
export function StudentResults() {
  const X = T.attendance.me
  const { data, error } = useApi<MyResult[]>('/me/results')
  const tone = (s: string) => (s === 'passed' ? 'ok' : s === 'failed' || s === 'absent' ? 'bad' : '')
  return (
    <div className="dr-results">
      <h1 className="d-h1">{X.title}</h1>
      <p className="dr-sub">{X.sub}</p>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.empty}</Empty> : (
        <div className="dr-card"><table className="dr-table">
          <thead><tr><th>{X.cols.exam}</th><th>{X.cols.subject}</th><th>{X.cols.date}</th><th>{X.cols.result}</th></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.event_id}><td>{r.title}</td><td>{r.subject ?? ''}</td><td><HDate d={r.date} /></td>
              <td><span className={'tag d-tag ' + tone(r.status)}>{r.result}</span>
                {r.locked && <span className="dr-locked">{X.locked}</span>}
                {r.status === 'absent' && <Link className="dr-link" to="/me/makeups">{X.toMakeup}</Link>}</td></tr>
          ))}</tbody>
        </table></div>
      )}
    </div>
  )
}
