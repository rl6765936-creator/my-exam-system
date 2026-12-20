import { Link } from 'react-router-dom'
import { short } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Loading, PageHead } from '../../ui'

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

export function StudentRequests() {
  const { data, error } = useApi<any[]>('/me/requests')
  return (
    <div>
      <PageHead title="הבקשות שלי" sub="בקשות דחייה ששלחת והתשובות עליהן" />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>לא שלחת בקשות</Empty> : (
        <div className="t-wrap"><table className="t">
          <thead><tr><th>מבחן</th><th>תאריך</th><th>עילה</th><th>מצב</th></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.id}><td>{r.event}{r.by_secretary && <div className="faint">הוגשה על ידי המזכירות</div>}</td><td className="num">{short(r.event_date)}</td><td>{r.reason}</td>
              <td><span className={'tag ' + (r.status === 'approved' ? 'ok' : r.status === 'rejected' ? 'bad' : r.status === 'pending' ? 'mark' : '')}>{r.status_label}</span>{r.decision_note && <div className="faint">{r.decision_note}</div>}</td></tr>
          ))}</tbody>
        </table></div>
      )}
    </div>
  )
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
