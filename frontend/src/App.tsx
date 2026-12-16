import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { post, put } from './api'
import { useAuth } from './auth'
import { hebDate, long, todayIso } from './dates'
import { useApi } from './hooks'
import { Icon, ToastProvider } from './ui'
import Login from './pages/Login'
import CoordinatorHome from './pages/CoordinatorHome'
import SecretaryToday from './pages/SecretaryToday'
import Board from './pages/Board'
import EventForm from './pages/EventForm'
import EventPage from './pages/EventPage'
import MyEvents from './pages/MyEvents'
import Debts from './pages/Debts'
import { SlotPage, Slots } from './pages/Slots'
import Assignments from './pages/Assignments'
import Calls from './pages/Calls'
import Graduates from './pages/Graduates'
import { ImportQueue, Imports } from './pages/Imports'
import InstitutionCalendar from './pages/InstitutionCalendar'
import Students from './pages/Students'
import Admin from './pages/Admin'
import SystemSettings from './pages/SystemSettings'
import { MissingReport, OldDebts } from './pages/Reports'
import Settings from './pages/Settings'
import Postpones from './pages/Postpones'
import Demo from './pages/Demo'
import StudentHome from './pages/student/StudentHome'
import StudentMakeups from './pages/student/StudentMakeups'
import { StudentMissing, StudentRequests, StudentResults } from './pages/student/StudentLists'

export default function App() {
  const { me, loading } = useAuth()
  if (loading) return <div className="empty" style={{ margin: 60 }}>טוען…</div>
  return (
    <ToastProvider>
      {!me ? (
        <Routes>
          <Route path="*" element={<Login />} />
        </Routes>
      ) : (
        <Shell>
          <Routes>
            <Route path="/" element={<Landing />} />
            {/* תלמידה */}
            <Route path="/me" element={<StudentHome />} />
            <Route path="/me/makeups" element={<StudentMakeups />} />
            <Route path="/me/missing" element={<StudentMissing />} />
            <Route path="/me/requests" element={<StudentRequests />} />
            <Route path="/me/results" element={<StudentResults />} />
            {/* צוות */}
            <Route path="/home" element={<CoordinatorHome />} />
            <Route path="/board" element={<Board />} />
            <Route path="/events/new" element={<EventForm />} />
            <Route path="/events/:id" element={<EventPage />} />
            <Route path="/events/:id/edit" element={<EventForm />} />
            <Route path="/coordinator/events" element={<MyEvents />} />
            <Route path="/coordinator/debts" element={<Debts mine />} />
            <Route path="/coordinator/calls" element={<Calls />} />
            <Route path="/coordinator/missing" element={<MissingReport />} />
            <Route path="/postpone" element={<Postpones />} />
            <Route path="/secretary/today" element={<SecretaryToday />} />
            <Route path="/secretary/assignments" element={<Assignments />} />
            <Route path="/secretary/slots" element={<Slots />} />
            <Route path="/slots/:id" element={<SlotPage />} />
            <Route path="/secretary/queue" element={<ImportQueue />} />
            <Route path="/secretary/imports" element={<Imports />} />
            <Route path="/secretary/graduates" element={<Graduates />} />
            <Route path="/secretary/calls" element={<Calls />} />
            <Route path="/secretary/calendar" element={<InstitutionCalendar />} />
            <Route path="/secretary/students" element={<Students />} />
            <Route path="/debts" element={<Debts />} />
            <Route path="/reports/missing" element={<MissingReport />} />
            <Route path="/reports/old-debts" element={<OldDebts />} />
            <Route path="/admin" element={<Admin />} />
            <Route path="/admin/settings" element={<SystemSettings />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/demo" element={<Demo />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Shell>
      )}
    </ToastProvider>
  )
}

function Landing() {
  const { me, has } = useAuth()
  if (!me) return null
  if (has('student')) return <Navigate to="/me" replace />
  if (has('coordinator')) return <Navigate to={me.settings?.landing === 'board' ? '/board' : '/home'} replace />
  if (has('secretary')) return <Navigate to="/secretary/today" replace />
  return <Navigate to="/board" replace />
}

function Shell({ children }: { children: ReactNode }) {
  const { me, has, logout } = useAuth()
  const isStudent = has('student')
  const count = useApi<{ count: number }>(has('coordinator') ? '/home/count' : null, { every: 120000 })
  const loc = useLocation()
  useEffect(() => {
    count.reload()
    window.scrollTo(0, 0)
  }, [loc.pathname]) // eslint-disable-line

  const L = (to: string, label: string, badge?: number) => (
    <NavLink to={to} end={to === '/home' || to === '/me'}>
      <span>{label}</span>
      {!!badge && <span className="count">{badge}</span>}
    </NavLink>
  )

  return (
    <div className="shell">
      <aside className="side no-print">
        <div className="brand">
          <b>לוח מבחנים</b>
          <span>מערכת ניהול מבחנים והשלמות</span>
        </div>
        <nav className="nav">
          {isStudent ? (
            <>
              {L('/me', 'הלוח שלי')}
              {L('/me/makeups', 'ההשלמות שלי')}
              {L('/me/missing', 'מה חסר לי')}
              {L('/me/requests', 'הבקשות שלי')}
              {L('/me/results', 'התוצאות שלי')}
            </>
          ) : (
            <>
              {has('coordinator') && (
                <>
                  {L('/home', 'מסך הבית', (count.data as any)?.count)}
                  {L('/events/new', 'אירוע חדש')}
                </>
              )}
              {has('secretary') && !has('coordinator') && L('/events/new', 'אירוע חדש')}
              {L('/board', 'לוח מרכזי')}
              {has('coordinator') && (
                <>
                  <div className="nav-sec">ההתמחות שלי</div>
                  {L('/coordinator/events', 'אירועים ורשימות')}
                  {L('/coordinator/debts', 'חובות השלמה')}
                  {L('/coordinator/missing', 'מה חסר')}
                  {L('/postpone', 'בקשות דחייה')}
                </>
              )}
              {has('secretary') && (
                <>
                  <div className="nav-sec">מזכירות</div>
                  {L('/secretary/today', 'מה מחכה לי היום')}
                  {L('/secretary/assignments', 'אישור שיבוצים')}
                  {L('/secretary/slots', 'מועדי השלמה')}
                  {L('/debts', 'כל החובות')}
                  {L('/secretary/calls', 'צינתוקים')}
                  {L('/secretary/imports', 'ייבוא קבצים')}
                  {L('/secretary/queue', 'תור שורות ייבוא')}
                  {L('/secretary/students', 'תלמידות ושיוכים')}
                  {L('/secretary/graduates', 'בוגרות')}
                  {L('/secretary/calendar', 'לוח שנה מוסדי')}
                  {L('/reports/missing', 'דוח מה חסר')}
                  {L('/reports/old-debts', 'חובות ותיקות')}
                </>
              )}
              {has('management') && (
                <>
                  <div className="nav-sec">הנהלה</div>
                  {L('/reports/missing', 'דוח מה חסר')}
                  {L('/debts', 'חובות פתוחים')}
                </>
              )}
              {has('super_secretary') && (
                <>
                  <div className="nav-sec">ניהול המערכת</div>
                  {L('/admin', 'משתמשות ומקצועות')}
                  {L('/admin/settings', 'הגדרות מערכת')}
                </>
              )}
              <div className="nav-sec">כללי</div>
              {has('coordinator', 'secretary', 'management') && L('/settings', 'הגדרות')}
              {L('/demo', 'כלי דמו')}
            </>
          )}
          <a href="#" onClick={(e) => { e.preventDefault(); logout() }}><span>יציאה</span><Icon name="out" /></a>
        </nav>
      </aside>
      <main className="main">
        <TopBar />
        {children}
      </main>
    </div>
  )
}

function TopBar() {
  const { me, has, refresh } = useAuth()
  const nav = useNavigate()
  const t = todayIso()
  if (!me) return null
  return (
    <>
      <header className="topbar no-print">
        <div className="who grow">
          <b>{me.full_name}</b>
          <div className="dates">
            {me.specializations.length > 0 && <span>{me.specializations.map((s) => s.name).join(' · ')} · </span>}
            {me.student && <span>{me.student.home_class} · </span>}
            <span>{hebDate(t, true)}</span> · <span>{long(t)}</span>
          </div>
        </div>
        {has('coordinator', 'secretary') && (
          <button className="btn primary" onClick={() => nav('/events/new')}><Icon name="plus" /> אירוע חדש</button>
        )}
        <Bell />
      </header>
      {me.unavailable && (
        <div className="banner">
          <Icon name="clock" />
          <span className="grow">את מסומנת כלא זמינה עד {long(me.unavailable.until)}. המחליפה: <b>{me.unavailable.substitute}</b>. העניינים שלך מגיעים אליה.</span>
          <button className="btn sm" onClick={async () => { await fetchBack(); refresh() }}>חזרתי מוקדם</button>
        </div>
      )}
      {me.substituting.map((s) => (
        <div className="banner ink" key={s.name}>
          <Icon name="user" /> <span>את מחליפה את {s.name} עד {long(s.until)}</span>
        </div>
      ))}
    </>
  )
}

async function fetchBack() {
  await put('/me/availability', { until: null })
}

type Notif = { id: number; title: string; body?: string; link?: string; read: boolean; urgent: boolean; created_at: string; action_label?: string }

function Bell() {
  const [open, setOpen] = useState(false)
  const { data, reload } = useApi<{ items: Notif[]; unread: number }>('/notifications', { every: 120000 })
  const nav = useNavigate()
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const h = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])
  const click = async (n: Notif) => {
    if (!n.read) await post(`/notifications/${n.id}/read`)
    setOpen(false)
    reload()
    if (n.link) nav(n.link)
  }
  return (
    <div className="bell" ref={ref}>
      <button className="btn" onClick={() => setOpen(!open)} aria-label="התראות"><Icon name="bell" /> התראות</button>
      {!!data?.unread && <span className="dot">{data.unread}</span>}
      {open && (
        <div className="pop">
          <div className="row spread" style={{ padding: '8px 14px', borderBottom: '2px solid var(--ink)' }}>
            <b>התראות</b>
            <button className="btn sm ghost" onClick={async () => { await post('/notifications/read-all'); reload() }}>סימון הכול כנקרא</button>
          </div>
          {!data?.items.length && <div className="empty" style={{ margin: 12 }}>אין התראות</div>}
          {data?.items.slice(0, 40).map((n) => (
            <div key={n.id} className={'pi' + (n.read ? '' : ' unread')} onClick={() => click(n)}>
              <div className="row spread top">
                <b style={{ fontWeight: 600 }}>{n.urgent && <span className="tag hot">דחוף</span>} {n.title}</b>
              </div>
              {n.body && <div className="faint" style={{ whiteSpace: 'pre-line' }}>{n.body}</div>}
              <div className="faint">{new Date(n.created_at).toLocaleString('he-IL', { dateStyle: 'short', timeStyle: 'short' })}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
