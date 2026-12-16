import { useNavigate, useSearchParams } from 'react-router-dom'
import { long } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, Seg, TypeTag } from '../ui'

const FILTERS: [string, string][] = [['', 'הכול'], ['pending_list', 'רשימות ממתינות'], ['no_attendance', 'עברו בלי נוכחות'], ['missing_form', 'בלי טופס השלמה']]

export default function MyEvents() {
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const filter = sp.get('filter') || ''
  const { data, error } = useApi<any[]>(`/events?scope=mine${filter ? `&filter=${filter}` : ''}`)
  return (
    <div>
      <PageHead title="האירועים שלי" sub="כל האירועים שבאחריותך, כולל טיוטות ורשימות נוכחות">
        <Seg value={filter} onChange={(v) => setSp(v ? { filter: v } : {})} options={FILTERS} />
      </PageHead>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין אירועים</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>אירוע</th><th>סוג</th><th>תאריך</th><th>קבוצה</th><th>תלמידות</th><th>מצב</th><th>רשימה</th></tr></thead>
            <tbody>{data.map((e) => (
              <tr key={e.id} onClick={() => nav(`/events/${e.id}`)} style={{ cursor: 'pointer' }}>
                <td><b>{e.title}</b></td>
                <td><TypeTag type={e.type} /></td>
                <td>{long(e.date)} <span className="num faint">{e.time}</span></td>
                <td>{e.group}</td>
                <td className="num">{e.students_count}</td>
                <td><span className={'tag ' + (e.status === 'published' ? 'ok' : e.status === 'pending' ? 'mark' : e.status === 'draft' ? 'dashed' : 'bad')}>{e.status_label}</span></td>
                <td>{{ none: '', pending: <span className="tag mark">ממתינה</span>, approved: <span className="tag ok">אושרה</span> }[e.list_status as string]}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
