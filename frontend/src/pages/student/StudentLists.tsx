import { Link } from 'react-router-dom'
import { post } from '../../api'
import { HDate } from '../../components/HDate'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Loading, useAct } from '../../ui'
import { PostponeDetailsView } from './PostponeFields'
import '../../design-student-v5.css'

/** הבקשות שלי (P1): כל בקשות הדחייה, עם סטטוס, נימוק הדחייה, ביטול כשהיא ממתינה והפניה להשלמה כשאושרה. */
export function StudentRequests() {
  const X = T.postponements
  const act = useAct()
  const { data, error, reload } = useApi<MyRequest[]>('/me/requests')
  const tone = (s: string) => (s === 'approved' ? 'sv-ok' : s === 'rejected' ? 'sv-bad' : s === 'pending' ? 'sv-wait' : '')
  return (
    <div className="sv-page">
      <h1 className="sv-h1">{X.mineTitle}</h1>
      <p className="sv-sub">{X.mineSub}</p>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.mineEmpty}</Empty> : (
        <div className="sv-sheet">
          <ul className="sv-list">{data.map((r) => (
            <li key={r.id} className="sv-row sv-req">
              <div className="sv-main">
                <b id={`req-${r.id}`} className="sv-title">{r.event}</b>
                <span className="sv-meta"><HDate d={r.event_date} /></span>
                {r.by_secretary && <span className="sv-meta">{X.byStaff}</span>}
              </div>
              <div className="sv-body">
                <div>{X.cols.reason}: {r.reason}{r.reason_text ? `, ${r.reason_text}` : ''}</div>
                <PostponeDetailsView details={r.details} note={r.note} />
                {r.decision_note && <div className="sv-meta">{r.decision_note}</div>}
                {r.makeup_link && <div><Link className="d-link" to={r.makeup_link}>{X.toMakeup}</Link></div>}
              </div>
              <div className="sv-side">
                <span className={'sv-chip ' + tone(r.status)}>{r.status_label}</span>
                {r.can_cancel && <button className="d-link" aria-describedby={`req-${r.id}`} onClick={async () => { if (await act(() => post(`/me/postpone/${r.id}/cancel`), X.cancelled)) reload() }}>{X.cancelRequest}</button>}
              </div>
            </li>
          ))}</ul>
        </div>
      )}
    </div>
  )
}

export type MyRequest = {
  id: number; event: string; event_date: string; reason: string; reason_text?: string | null; details?: Record<string, any> | null; note?: string | null; status: string; status_label: string
  decision_note?: string | null; by_secretary: boolean; can_cancel: boolean; makeup_link: string | null
}

type MyResult = { event_id: number; title: string; date: string; subject: string | null; status: string; result: string; locked?: boolean }

/** התוצאות שלי (056, U1): "לא עשתה מבחן" מיד אחרי הזנת הנוכחות; עברה / לא עברה – כשהוזנה רשימת מי שלא
 *  עברה. בלי ציון. מבחן שעברה – נעול, בלי פעולות. */
export function StudentResults() {
  const X = T.attendance.me
  const { data, error } = useApi<MyResult[]>('/me/results')
  const tone = (s: string) => (s === 'passed' ? 'sv-ok' : s === 'failed' || s === 'absent' ? 'sv-bad' : '')
  return (
    <div className="sv-page">
      <h1 className="sv-h1">{X.title}</h1>
      <p className="sv-sub">{X.sub}</p>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.empty}</Empty> : (
        <div className="sv-sheet">
          <ul className="sv-list">{data.map((r) => (
            <li key={r.event_id} className="sv-row sv-res">
              <div className="sv-main">
                <b className="sv-title">{r.title}</b>
                <span className="sv-meta">{r.subject ? <>{r.subject} · </> : null}<HDate d={r.date} /></span>
              </div>
              <div className="sv-side">
                <span className={'sv-chip ' + tone(r.status)}>{r.result}</span>
                {r.locked && <span className="sv-meta">{X.locked}</span>}
                {r.status === 'absent' && <Link className="d-link" to="/me/makeups">{X.toMakeup}</Link>}
              </div>
            </li>
          ))}</ul>
        </div>
      )}
    </div>
  )
}
