import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { post, put } from './api'
import { Landing, RequireRole } from './access'
import { useAuth } from './auth'
import { hebDate, long, todayIso } from './dates'
import { useApi } from './hooks'
import { T } from './texts'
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
  if (loading) return <div className="empty" style={{ margin: 60 }}>{T.app.loading}</div>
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
            {/* תלמידה. ההרשאות לכל מסך: ROUTE_ROLES ב-access.tsx */}
            <Route path="/me" element={<RequireRole pattern="/me"><StudentHome /></RequireRole>} />
            <Route path="/me/makeups" element={<RequireRole pattern="/me/makeups"><StudentMakeups /></RequireRole>} />
            <Route path="/me/missing" element={<RequireRole pattern="/me/missing"><StudentMissing /></RequireRole>} />
            <Route path="/me/requests" element={<RequireRole pattern="/me/requests"><StudentRequests /></RequireRole>} />
            <Route path="/me/results" element={<RequireRole pattern="/me/results"><StudentResults /></RequireRole>} />
            {/* צוות */}
            <Route path="/home" element={<RequireRole pattern="/home"><CoordinatorHome /></RequireRole>} />
            <Route path="/board" element={<RequireRole pattern="/board"><Board /></RequireRole>} />
            <Route path="/events/new" element={<RequireRole pattern="/events/new"><EventForm /></RequireRole>} />
            <Route path="/events/:id" element={<RequireRole pattern="/events/:id"><EventPage /></RequireRole>} />
            <Route path="/events/:id/edit" element={<RequireRole pattern="/events/:id/edit"><EventForm /></RequireRole>} />
            <Route path="/coordinator/events" element={<RequireRole pattern="/coordinator/events"><MyEvents /></RequireRole>} />
            <Route path="/coordinator/debts" element={<RequireRole pattern="/coordinator/debts"><Debts mine /></RequireRole>} />
            <Route path="/coordinator/calls" element={<RequireRole pattern="/coordinator/calls"><Calls /></RequireRole>} />
            <Route path="/coordinator/missing" element={<RequireRole pattern="/coordinator/missing"><MissingReport /></RequireRole>} />
            <Route path="/postpone" element={<RequireRole pattern="/postpone"><Postpones /></RequireRole>} />
            <Route path="/secretary/today" element={<RequireRole pattern="/secretary/today"><SecretaryToday /></RequireRole>} />
            <Route path="/secretary/assignments" element={<RequireRole pattern="/secretary/assignments"><Assignments /></RequireRole>} />
            <Route path="/secretary/slots" element={<RequireRole pattern="/secretary/slots"><Slots /></RequireRole>} />
            <Route path="/slots/:id" element={<RequireRole pattern="/slots/:id"><SlotPage /></RequireRole>} />
            <Route path="/secretary/queue" element={<RequireRole pattern="/secretary/queue"><ImportQueue /></RequireRole>} />
            <Route path="/secretary/imports" element={<RequireRole pattern="/secretary/imports"><Imports /></RequireRole>} />
            <Route path="/secretary/graduates" element={<RequireRole pattern="/secretary/graduates"><Graduates /></RequireRole>} />
            <Route path="/secretary/calls" element={<RequireRole pattern="/secretary/calls"><Calls /></RequireRole>} />
            <Route path="/secretary/calendar" element={<RequireRole pattern="/secretary/calendar"><InstitutionCalendar /></RequireRole>} />
            <Route path="/secretary/students" element={<RequireRole pattern="/secretary/students"><Students /></RequireRole>} />
            <Route path="/debts" element={<RequireRole pattern="/debts"><Debts /></RequireRole>} />
            <Route path="/reports/missing" element={<RequireRole pattern="/reports/missing"><MissingReport /></RequireRole>} />
            <Route path="/reports/old-debts" element={<RequireRole pattern="/reports/old-debts"><OldDebts /></RequireRole>} />
            <Route path="/admin" element={<RequireRole pattern="/admin"><Admin /></RequireRole>} />
            <Route path="/admin/settings" element={<RequireRole pattern="/admin/settings"><SystemSettings /></RequireRole>} />
            <Route path="/settings" element={<RequireRole pattern="/settings"><Settings /></RequireRole>} />
            <Route path="/demo" element={<RequireRole pattern="/demo"><Demo /></RequireRole>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Shell>
      )}
    </ToastProvider>
  )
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
          <b>{T.app.brand}</b>
          <span>{T.app.tagline}</span>
        </div>
        <nav className="nav">
          {isStudent ? (
            <>
              {L('/me', T.nav.student.home)}
              {L('/me/makeups', T.nav.student.makeups)}
              {L('/me/missing', T.nav.student.missing)}
              {L('/me/requests', T.nav.student.requests)}
              {L('/me/results', T.nav.student.results)}
            </>
          ) : (
            <>
              {has('coordinator') && (
                <>
                  {L('/home', T.nav.home, (count.data as any)?.count)}
                  {L('/events/new', T.app.newEvent)}
                </>
              )}
              {has('secretary') && !has('coordinator') && L('/events/new', T.app.newEvent)}
              {L('/board', T.nav.board)}
              {has('coordinator') && (
                <>
                  <div className="nav-sec">{T.nav.sections.coordinator}</div>
                  {L('/coordinator/events', T.nav.coordinator.events)}
                  {L('/coordinator/debts', T.nav.coordinator.debts)}
                  {L('/coordinator/missing', T.nav.coordinator.missing)}
                  {L('/postpone', T.nav.coordinator.postpones)}
                </>
              )}
              {has('secretary') && (
                <>
                  <div className="nav-sec">{T.nav.sections.secretary}</div>
                  {L('/secretary/today', T.nav.secretary.today)}
                  {L('/secretary/assignments', T.nav.secretary.assignments)}
                  {L('/secretary/slots', T.nav.secretary.slots)}
                  {L('/debts', T.nav.secretary.allDebts)}
                  {L('/secretary/calls', T.nav.secretary.calls)}
                  {L('/secretary/imports', T.nav.secretary.imports)}
                  {L('/secretary/queue', T.nav.secretary.queue)}
                  {L('/secretary/students', T.nav.secretary.students)}
                  {L('/secretary/graduates', T.nav.secretary.graduates)}
                  {L('/secretary/calendar', T.nav.secretary.calendar)}
                  {L('/reports/missing', T.nav.secretary.missingReport)}
                  {L('/reports/old-debts', T.nav.secretary.oldDebts)}
                </>
              )}
              {has('management') && (
                <>
                  <div className="nav-sec">{T.nav.sections.management}</div>
                  {L('/reports/missing', T.nav.management.missingReport)}
                  {L('/debts', T.nav.management.openDebts)}
                </>
              )}
              {has('super_secretary') && (
                <>
                  <div className="nav-sec">{T.nav.sections.admin}</div>
                  {L('/admin', T.nav.admin.users)}
                  {L('/admin/settings', T.nav.admin.systemSettings)}
                </>
              )}
              <div className="nav-sec">{T.nav.sections.general}</div>
              {has('coordinator', 'secretary', 'management') && L('/settings', T.nav.settings)}
              {L('/demo', T.nav.demo)}
            </>
          )}
          <a href="#" onClick={(e) => { e.preventDefault(); logout() }}><span>{T.app.logout}</span><Icon name="out" /></a>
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
          <button className="btn primary" onClick={() => nav('/events/new')}><Icon name="plus" /> {T.app.newEvent}</button>
        )}
        <Bell />
      </header>
      {me.unavailable && (
        <div className="banner">
          <Icon name="clock" />
          <span className="grow">{T.app.unavailableUntil} {long(me.unavailable.until)}. {T.app.substitute} <b>{me.unavailable.substitute}</b>. {T.app.routedToSubstitute}</span>
          <button className="btn sm" onClick={async () => { await fetchBack(); refresh() }}>{T.app.backEarly}</button>
        </div>
      )}
      {me.substituting.map((s) => (
        <div className="banner ink" key={s.name}>
          <Icon name="user" /> <span>{T.app.substituting(s.name, long(s.until))}</span>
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
      <button className="btn" onClick={() => setOpen(!open)} aria-label={T.app.notifications}><Icon name="bell" /> {T.app.notifications}</button>
      {!!data?.unread && <span className="dot">{data.unread}</span>}
      {open && (
        <div className="pop">
          <div className="row spread" style={{ padding: '8px 14px', borderBottom: '2px solid var(--ink)' }}>
            <b>{T.app.notifications}</b>
            <button className="btn sm ghost" onClick={async () => { await post('/notifications/read-all'); reload() }}>{T.app.markAllRead}</button>
          </div>
          {!data?.items.length && <div className="empty" style={{ margin: 12 }}>{T.app.noNotifications}</div>}
          {data?.items.slice(0, 40).map((n) => (
            <div key={n.id} className={'pi' + (n.read ? '' : ' unread')} onClick={() => click(n)}>
              <div className="row spread top">
                <b style={{ fontWeight: 600 }}>{n.urgent && <span className="tag hot">{T.app.urgent}</span>} {n.title}</b>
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
