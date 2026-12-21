// "האירועים שלי" (משימה 017): כל האירועים שהמרכזת מנהלת. הסינון לפי תחום האחריות נעשה בשרת.
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { HDate } from '../components/HDate'
import { eventStatusTag } from '../eventStatus'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Icon, Loading, PageHead, Seg, TypeTag } from '../ui'

const t = T.events
const FILTERS: [string, string][] = [
  ['', t.filters.all], ['pending_list', t.filters.pendingList], ['no_attendance', t.filters.noAttendance],
  ['missing_form', t.filters.missingForm],
]

type EventRow = {
  id: number; title: string; type: string; date: string; time: string; group: string
  students_count: number; status: string; status_label: string; list_status?: string
}

export default function MyEvents() {
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const filter = sp.get('filter') || ''
  const { data, error } = useApi<EventRow[]>(`/events?scope=mine${filter ? `&filter=${filter}` : ''}`)
  return (
    <div>
      <PageHead title={t.myTitle} sub={t.mySub}>
        <Seg value={filter} onChange={(v) => setSp(v ? { filter: v } : {})} options={FILTERS} />
        <button className="btn primary" onClick={() => nav('/events/new')}><Icon name="plus" /> {T.app.newEvent}</button>
      </PageHead>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{t.empty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr>
              <th>{t.cols.event}</th><th>{t.cols.type}</th><th>{t.cols.date}</th><th>{t.cols.group}</th>
              <th>{t.cols.students}</th><th>{t.cols.status}</th><th>{t.cols.list}</th>
            </tr></thead>
            <tbody>{data.map((e) => (
              <tr key={e.id} onClick={() => nav(`/events/${e.id}`)} style={{ cursor: 'pointer' }}>
                {/* הקישור נותן גישה במקלדת (FIX73); הלחיצה על השורה נשארת קיצור לעכבר, ולא מנווטת פעמיים */}
                <td><Link to={`/events/${e.id}`} onClick={(x) => x.stopPropagation()}><b>{e.title}</b></Link></td>
                <td><TypeTag type={e.type} /></td>
                <td><HDate d={e.date} long /> <span className="num faint">{e.time}</span></td>
                <td>{e.group}</td>
                <td className="num">{e.students_count}</td>
                <td><span className={eventStatusTag(e.status)}>{e.status_label}</span></td>
                <td>{e.list_status === 'pending' ? <span className="tag mark">{t.listPending}</span>
                  : e.list_status === 'approved' ? <span className="tag ok">{t.listApproved}</span> : null}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
