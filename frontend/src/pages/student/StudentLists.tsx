import { Link } from 'react-router-dom'
import { post } from '../../api'
import { short } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Loading, PageHead, useAct } from '../../ui'

export function StudentMissing() {
  const { data, error } = useApi<any[]>('/me/missing')
  return (
    <div>
      <PageHead title={T.nav.student.missing} sub="מבחנים, בחנים וצפייה בשיעורים שעוד לא השלמת השנה" />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>לא חסר לך כלום</Empty> : (
        <div className="t-wrap"><table className="t">
          <thead><tr><th>סוג</th><th>פריט</th><th>מקצוע</th><th>תאריך</th><th /></tr></thead>
          <tbody>{data.map((m, i) => <tr key={i}><td><span className="tag">{m.kind_label}</span></td><td>{m.item}</td><td>{m.subject}</td><td className="num">{short(m.date)}</td><td>{m.completed && <span className="tag ok">הושלם</span>}</td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  )
}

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
          <thead><tr><th>{X.cols.exam}</th><th>{X.cols.date}</th><th>{X.cols.reason}</th><th>{X.cols.status}</th><th /></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.id}>
              <td>{r.event}{r.by_secretary && <div className="faint">{X.byStaff}</div>}</td>
              <td className="num">{short(r.event_date)}</td>
              <td>{r.reason}{r.reason_text && <div className="faint">{r.reason_text}</div>}</td>
              <td><span className={'tag ' + tone(r.status)}>{r.status_label}</span>
                {r.decision_note && <div className="faint">{r.decision_note}</div>}
                {r.makeup_link && <div><Link to={r.makeup_link}>{X.toMakeup}</Link></div>}</td>
              <td>{r.can_cancel && <button className="btn sm" onClick={async () => { if (await act(() => post(`/me/postpone/${r.id}/cancel`), X.cancelled)) reload() }}>{X.cancelRequest}</button>}</td>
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

const MARK: Record<string, string> = { passed: '✅ ', absent: '❌ ' }

/** התוצאות שלי (056, U1): "לא עשתה מבחן" מיד אחרי הזנת הנוכחות; עברה / לא עברה – כשהוזנה רשימת מי שלא
 *  עברה. בלי ציון. מבחן שעברה – נעול, בלי פעולות. */
export function StudentResults() {
  const X = T.attendance.me
  const { data, error } = useApi<MyResult[]>('/me/results')
  const tone = (s: string) => (s === 'passed' ? 'ok' : s === 'failed' || s === 'absent' ? 'bad' : '')
  return (
    <div>
      <PageHead title={X.title} sub={X.sub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.empty}</Empty> : (
        <div className="t-wrap"><table className="t">
          <thead><tr><th>{X.cols.exam}</th><th>{X.cols.subject}</th><th>{X.cols.date}</th><th>{X.cols.result}</th></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.event_id}><td>{r.title}</td><td>{r.subject ?? ''}</td><td className="num">{short(r.date)}</td>
              <td><span className={'tag ' + tone(r.status)}>{MARK[r.status] ?? ''}{r.result}</span>
                {r.locked && <div className="faint">{X.locked}</div>}
                {r.status === 'absent' && <div><Link to="/me/makeups">{X.toMakeup}</Link></div>}</td></tr>
          ))}</tbody>
        </table></div>
      )}
    </div>
  )
}
