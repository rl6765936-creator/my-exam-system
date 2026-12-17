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

export function StudentResults() {
  const { data, error } = useApi<any[]>('/me/results')
  return (
    <div>
      <PageHead title="התוצאות שלי" sub="עברה או לא עברה, לפי רשימות שאושרו" />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין עדיין תוצאות</Empty> : (
        <div className="t-wrap"><table className="t">
          <thead><tr><th>מבחן</th><th>תאריך</th><th>תוצאה</th></tr></thead>
          <tbody>{data.map((r, i) => <tr key={i}><td>{r.title}</td><td className="num">{short(r.date)}</td><td><span className={'tag ' + (r.result === 'עברה' ? 'ok' : r.result === 'לא עברה' ? 'bad' : '')}>{r.result}</span></td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  )
}
