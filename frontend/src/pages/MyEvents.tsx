// "האירועים שלי" (משימה 017): כל האירועים שהמרכזת מנהלת. הסינון לפי תחום האחריות נעשה בשרת.
// עיצוב STAFF: אריחי מדדים, סינון בעיגולים וטבלה קומפקטית.
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import '../design-staff-events.css'
import { HDate } from '../components/HDate'
import { StaffEmpty, StaffHead, StatTiles } from '../components/StaffUI'
import { todayIso } from '../dates'
import { eventStatusTag } from '../eventStatus'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Icon, Loading, TypeTag } from '../ui'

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
  const S = T.stEvents
  const today = todayIso()
  const total = data?.length ?? 0
  const pct = (n: number) => (total ? Math.round((n / total) * 100) : 0)
  const upcoming = (data || []).filter((e) => e.date >= today && e.status === 'published').length
  const listPending = (data || []).filter((e) => e.list_status === 'pending').length
  const listApproved = (data || []).filter((e) => e.list_status === 'approved').length
  return (
    <div>
      <StaffHead title={t.myTitle} sub={t.mySub}>
        <button type="button" className="st-btn st-btn-primary" onClick={() => nav('/events/new')}><Icon name="plus" /> {T.app.newEvent}</button>
      </StaffHead>
      {data && data.length > 0 && (
        <StatTiles tiles={[
          { key: 'total', value: total, label: S.tileTotal, pct: 100, color: 'var(--d-ink)' },
          { key: 'upcoming', value: upcoming, label: S.tileUpcoming, pct: pct(upcoming), color: 'var(--d-blue)' },
          { key: 'pending', value: listPending, label: S.tileListPending, pct: pct(listPending), color: 'var(--d-yellow)' },
          { key: 'approved', value: listApproved, label: S.tileResults, pct: pct(listApproved), color: 'var(--st-dot-green)' },
        ]} />
      )}
      <div className="se-bar" role="group" aria-label={S.filtersLabel}>
        {FILTERS.map(([v, l]) => (
          <button key={v} type="button" className={'st-filter' + (filter === v ? ' st-filter-on' : '')} aria-pressed={filter === v}
            onClick={() => setSp(v ? { filter: v } : {})}>{l}</button>
        ))}
      </div>
      {!data ? <Loading error={error} /> : !data.length ? <StaffEmpty title={t.empty} /> : (
        <table className="st-table">
          <thead><tr>
            <th>{t.cols.event}</th><th>{t.cols.type}</th><th>{t.cols.date}</th><th>{t.cols.group}</th>
            <th>{t.cols.students}</th><th>{t.cols.status}</th><th>{t.cols.list}</th>
          </tr></thead>
          <tbody>{data.map((e) => (
            <tr key={e.id} className={'st-click' + (e.list_status === 'pending' ? ' st-hot' : '')} onClick={() => nav(`/events/${e.id}`)}>
              {/* הקישור נותן גישה במקלדת (FIX73); הלחיצה על השורה נשארת קיצור לעכבר, ולא מנווטת פעמיים */}
              <td><Link to={`/events/${e.id}`} onClick={(x) => x.stopPropagation()}><b>{e.title}</b></Link></td>
              <td><TypeTag type={e.type} /></td>
              <td><HDate d={e.date} long /> <span className="st-num" style={{ color: 'var(--d-text-3)' }}>{e.time}</span></td>
              <td>{e.group}</td>
              <td className="st-num">{e.students_count}</td>
              <td><span className={eventStatusTag(e.status)}>{e.status_label}</span></td>
              <td>{e.list_status === 'pending' ? <span className="tag mark">{t.listPending}</span>
                : e.list_status === 'approved' ? <span className="tag ok">{t.listApproved}</span> : null}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  )
}
