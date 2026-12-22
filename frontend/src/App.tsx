import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { errorText, post, put } from './api'
import { Landing, RequireRole } from './access'
import CoordinatorSetup from './components/CoordinatorSetup'
import StaffNav from './components/StaffNav'
import QuickSearch from './components/QuickSearch'
import AssistantBox, { AssistantSummary } from './components/AssistantBox'
import { useAuth } from './auth'
import { long } from './dates'
import { HDate } from './components/HDate'
import { useApi } from './hooks'
import { T } from './texts'
import { Icon, ToastProvider, useToast } from './ui'
import { useIdleLogout } from './idle'
import { useRestDay } from './restDay'
import { STUDENT_NAV, useMakeupsWaiting } from './studentNav'
import { staffTitle } from './staffTitles'
import Login from './pages/Login'
import ChangePassword from './pages/auth/ChangePassword'
import ForgotPassword from './pages/auth/ForgotPassword'
import ResetPassword from './pages/auth/ResetPassword'
import CoordinatorHome from './pages/CoordinatorHome'
import SecretaryToday from './pages/SecretaryToday'
import Board from './pages/Board'
import EventForm from './pages/EventForm'
import EventPage from './pages/EventPage'
import MyEvents from './pages/MyEvents'
import Debts from './pages/Debts'
import { SlotPage, Slots } from './pages/Slots'
import MakeupLookup from './pages/MakeupLookup'
import Calls from './pages/Calls'
import Graduates from './pages/Graduates'
import { ImportQueue, Imports } from './pages/Imports'
import ImportClashes from './pages/ImportClashes'
import { QuizRecords } from './pages/QuizRecords'
import InstitutionCalendar from './pages/InstitutionCalendar'
import Students from './pages/Students'
import StudentPasswords from './pages/StudentPasswords'
import Admin from './pages/Admin'
import StaffImport from './pages/StaffImport'
import SystemSettings from './pages/SystemSettings'
import HomeClasses from './pages/HomeClasses' // U11 (#452)
import SuperRequests from './pages/SuperRequests'
import { OldDebts } from './pages/Reports'
import Settings from './pages/Settings'
import Postpones from './pages/Postpones'
import Demo from './pages/Demo'
import StudentHome from './pages/student/StudentHome'
import StudentMakeups from './pages/student/StudentMakeups'
import { StudentRequests, StudentResults } from './pages/student/StudentLists'
import { ApprovalPage, ApprovalsList } from './pages/Approvals'
import { HandledButton } from './components/HandledButton'
import Eligibility from './pages/Eligibility'
import OnBehalf from './pages/OnBehalf'
import MySettings from './pages/MySettings'
import ClassMessages, { ClassMessagePage } from './pages/ClassMessages'
import { useInstitutionName } from './institution'

/** שבת וחג (החלטה 900): השרת סגור, ובמקום כל מסך מוצגת הודעה עם שעת הפתיחה. */
function RestClosed({ message }: { message: string }) {
  return (
    <div className="card" style={{ maxWidth: 520, margin: '80px auto', textAlign: 'center' }}>
      <h1>{T.app.restTitle}</h1>
      <p>{message}</p>
      <button className="btn" onClick={() => window.location.reload()}>{T.app.restRetry}</button>
    </div>
  )
}

/** "מי אני" לא נטען בגלל תקלה זמנית: הודעה וניסיון חוזר, בלי לנתק (החלטה 1210). */
function LoadFailed({ message }: { message: string }) {
  const { refresh, logout } = useAuth()
  const [busy, setBusy] = useState(false)
  const retry = async () => {
    setBusy(true)
    await refresh()
    setBusy(false)
  }
  return (
    <div className="card stack" style={{ maxWidth: 520, margin: '80px auto', textAlign: 'center' }}>
      <div className="note bad" role="alert">{message}</div>
      <div className="row" style={{ justifyContent: 'center' }}>
        <button className="btn primary" disabled={busy} onClick={retry}>{T.app.retry}</button>
        <button className="btn ghost" onClick={logout}>{T.app.logout}</button>
      </div>
    </div>
  )
}

/** מרכיבה מחדש את המסך לפי הנתיב (לא לפי query של לשוניות) ולפי state.reset שלחיצה בסרגל הצד מוסיפה: חזרה נקייה למסך הראשי של הנושא */
function KeyedRoutes({ children }: { children: React.ReactNode }) {
  const loc = useLocation()
  const reset = (loc.state as { reset?: number } | null)?.reset ?? ''
  return <Routes key={loc.pathname + '|' + reset}>{children}</Routes>
}

export default function App() {
  const { me, loading, loadError } = useAuth()
  const rest = useRestDay()
  if (rest) return <RestClosed message={rest} />
  if (loading) return <div className="empty" style={{ margin: 60 }}>{T.app.loading}</div>
  if (!me && loadError) return <LoadFailed message={loadError} />
  return (
    <ToastProvider>
      {!me ? (
        <Routes>
          {/* מסכים בלי התחברות (משימה 107) */}
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="*" element={<Login />} />
        </Routes>
      ) : me.must_change_password ? (
        <ChangePassword />
      ) : (
        <Shell>
          <KeyedRoutes>
            <Route path="/" element={<Landing />} />
            {/* תלמידה. ההרשאות לכל מסך: ROUTE_ROLES ב-access.tsx */}
            <Route path="/me" element={<RequireRole pattern="/me"><StudentHome /></RequireRole>} />
            <Route path="/me/makeups" element={<RequireRole pattern="/me/makeups"><StudentMakeups /></RequireRole>} />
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
            <Route path="/coordinator/eligibility" element={<RequireRole pattern="/coordinator/eligibility"><Eligibility /></RequireRole>} />
            <Route path="/coordinator/makeup-lookup" element={<RequireRole pattern="/coordinator/makeup-lookup"><MakeupLookup /></RequireRole>} />
            <Route path="/coordinator/settings" element={<RequireRole pattern="/coordinator/settings"><MySettings /></RequireRole>} />
            <Route path="/coordinator/calls" element={<RequireRole pattern="/coordinator/calls"><Calls /></RequireRole>} />
            <Route path="/secretary/on-behalf" element={<RequireRole pattern="/secretary/on-behalf"><OnBehalf /></RequireRole>} />
            <Route path="/postpone" element={<RequireRole pattern="/postpone"><Postpones /></RequireRole>} />
            <Route path="/secretary/today" element={<RequireRole pattern="/secretary/today"><SecretaryToday /></RequireRole>} />
            <Route path="/makeup-sessions" element={<RequireRole pattern="/makeup-sessions"><Slots /></RequireRole>} />
            <Route path="/slots/:id" element={<RequireRole pattern="/slots/:id"><SlotPage /></RequireRole>} />
            <Route path="/secretary/queue" element={<RequireRole pattern="/secretary/queue"><ImportQueue /></RequireRole>} />
            <Route path="/secretary/imports" element={<RequireRole pattern="/secretary/imports"><Imports /></RequireRole>} />
            <Route path="/quiz-records" element={<RequireRole pattern="/quiz-records"><QuizRecords /></RequireRole>} />
            <Route path="/secretary/graduates" element={<RequireRole pattern="/secretary/graduates"><Graduates /></RequireRole>} />
            <Route path="/secretary/calls" element={<RequireRole pattern="/secretary/calls"><Calls /></RequireRole>} />
            <Route path="/secretary/calendar" element={<RequireRole pattern="/secretary/calendar"><InstitutionCalendar /></RequireRole>} />
            <Route path="/secretary/students" element={<RequireRole pattern="/secretary/students"><Students /></RequireRole>} />
            <Route path="/secretary/student-passwords" element={<RequireRole pattern="/secretary/student-passwords"><StudentPasswords /></RequireRole>} />
            <Route path="/debts" element={<RequireRole pattern="/debts"><Debts /></RequireRole>} />
            <Route path="/reports/old-debts" element={<RequireRole pattern="/reports/old-debts"><OldDebts /></RequireRole>} />
            <Route path="/admin" element={<RequireRole pattern="/admin"><Admin /></RequireRole>} />
            <Route path="/admin/settings" element={<RequireRole pattern="/admin/settings"><SystemSettings /></RequireRole>} />
            <Route path="/home-classes" element={<RequireRole pattern="/home-classes"><HomeClasses /></RequireRole>} />
            <Route path="/admin/staff-import" element={<RequireRole pattern="/admin/staff-import"><StaffImport /></RequireRole>} />
            <Route path="/settings" element={<RequireRole pattern="/settings"><Settings /></RequireRole>} />
            <Route path="/demo" element={<RequireRole pattern="/demo"><Demo /></RequireRole>} />
            <Route path="/import-clashes" element={<RequireRole pattern="/import-clashes"><ImportClashes /></RequireRole>} />
            <Route path="/approvals" element={<RequireRole pattern="/approvals"><ApprovalsList /></RequireRole>} />
            <Route path="/approvals/:id" element={<RequireRole pattern="/approvals/:id"><ApprovalPage /></RequireRole>} />
            <Route path="/messages" element={<RequireRole pattern="/messages"><ClassMessages /></RequireRole>} />
            <Route path="/messages/:id" element={<RequireRole pattern="/messages/:id"><ClassMessagePage /></RequireRole>} />
            <Route path="/super/requests" element={<RequireRole pattern="/super/requests"><SuperRequests /></RequireRole>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </KeyedRoutes>
        </Shell>
      )}
    </ToastProvider>
  )
}

export function Shell({ children }: { children: ReactNode }) {
  const { me, has, logout } = useAuth()
  const isStudent = has('student')
  const org = useInstitutionName() // U16: שם הסמינר מההגדרות (ריק = לא מוצג)
  useIdleLogout(me?.idle_logout_minutes, logout)
  const count = useApi<{ count: number }>(has('coordinator') ? '/home/count' : null, { every: 120000 })
  const waiting = useMakeupsWaiting(isStudent)
  const loc = useLocation()
  const mainRef = useRef<HTMLElement>(null)
  const firstRender = useRef(true)
  useEffect(() => {
    count.reload()
    if (isStudent) waiting.reload()
    window.scrollTo(0, 0)
    // נגישות: כותרת הדפדפן לפי המסך, ובמעבר מסך הפוקוס עובר לתוכן (לא בטעינה הראשונה: קישור הדילוג נשאר ראשון)
    const page = STUDENT_NAV.find((n) => n.to === loc.pathname)?.label ?? staffTitle(loc.pathname)
    document.title = T.app.docTitle(page, org)
    if (firstRender.current) firstRender.current = false
    else mainRef.current?.focus({ preventScroll: true })
  }, [loc.pathname, org]) // eslint-disable-line

  if (isStudent) {
    return (
      <div className="student-ui d-shell">
        <a href="#main" className="skip-link no-print" onClick={(e) => { e.preventDefault(); mainRef.current?.focus() }}>{T.app.skipToContent}</a>
        <aside className="d-side no-print">
          <TopBar />
          <div className="d-brand">
            <b>{T.app.studentBrand}</b>
            <span>{T.app.studentTagline}</span>
            {org && <span className="brand-org" data-testid="brand-org">{org}</span>}
          </div>
          <nav className="d-sidenav" aria-label={T.app.mainNav}>
            {STUDENT_NAV.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.to === '/me'} className={({ isActive }) => 'd-nav' + (isActive ? ' d-nav-on' : '')} aria-describedby={n.to === '/me/makeups' && waiting.count > 0 ? 'd-makeups-waiting' : undefined}>
                <span>{n.label}</span>
                {n.to === '/me/makeups' && waiting.count > 0 && (
                  <>
                    <span className="d-badge" aria-hidden="true">{waiting.count}</span>
                    <span id="d-makeups-waiting" className="sr-only">{T.nav.student.makeupsWaiting(waiting.count)}</span>
                  </>
                )}
              </NavLink>
            ))}
          </nav>
          <div className="d-user">
            <div>
              <div className="d-user-name">{me?.full_name}</div>
              {me?.student && <div className="d-user-sub">{me.student.home_class}</div>}
            </div>
            <a href="#" className="d-link" onClick={(e) => { e.preventDefault(); logout() }}>{T.app.logout}</a>
          </div>
        </aside>
        <main className="d-main d-paper" id="main" tabIndex={-1} ref={mainRef}>
          <div className="d-margin-line" aria-hidden="true" />
          {org && <div className="print-only print-org" data-testid="print-org">{org}</div>}
          {children}
        </main>
      </div>
    )
  }

  const role = has('coordinator') ? 'coordinator' : has('secretary') ? 'secretary' : 'admin'
  const specs = me?.specializations.map((x) => x.name).join(' · ')
  return (
    <div className="staff-ui d-shell">
      <a href="#main" className="skip-link no-print" onClick={(e) => { e.preventDefault(); mainRef.current?.focus() }}>{T.app.skipToContent}</a>
      <aside className="d-side no-print">
        <header className="d-topbar no-print"><Bell /></header>
        <div className="d-brand">
          <b>{T.app.studentBrand}</b>
          <span>{T.app.staffTagline[role]}</span>
          {org && <span className="brand-org" data-testid="brand-org">{org}</span>}
        </div>
        {has('coordinator', 'secretary', 'super_role') && <div className="d-search no-print"><QuickSearch /></div>}
        <nav className="d-sidenav" aria-label={T.app.mainNav}>
          <StaffNav has={has} homeCount={(count.data as any)?.count} />
        </nav>
        <div className="d-user">
          <div>
            <div className="d-user-name">{me?.full_name}</div>
            <div className="d-user-sub">{[T.app.staffRole[role], specs].filter(Boolean).join(' · ')}</div>
          </div>
          <a href="#" className="d-link" onClick={(e) => { e.preventDefault(); logout() }}>{T.app.logout}</a>
        </div>
      </aside>
      <main className="d-main st-sheet" id="main" tabIndex={-1} ref={mainRef}>
        {org && <div className="print-only print-org" data-testid="print-org">{org}</div>}
        <div className="st-notices">
          <AssistantSummary />
          <Banners />
          {has('coordinator') && <CoordinatorSetup />}
        </div>
        <div className="st-content">{children}</div>
      </main>
      {/* העוזרת: כפתור צף בפינה השמאלית התחתונה (אחרי התוכן גם בסדר המקלדת) */}
      {has('coordinator', 'secretary', 'super_role') && <AssistantBox />}
    </div>
  )
}

function TopBar() {
  const { me } = useAuth()
  if (!me) return null
  return (
    <>
      <header className="d-topbar no-print"><Bell /></header>
      <Banners />
    </>
  )
}

function Banners() {
  const { me, refresh } = useAuth()
  if (!me) return null
  return (
    <>
      {me.unavailable && (
        <div className="banner">
          <Icon name="clock" />
          <span className="grow">{T.app.unavailableUntil} <HDate d={me.unavailable.until} long />. {T.app.substitute} <b>{me.unavailable.substitute}</b>. {T.app.routedToSubstitute}</span>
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

type Notif = { id: number; title: string; body?: string; link?: string; read: boolean; urgent: boolean; created_at: string; action_label?: string; needs_action?: boolean; handled_at?: string | null }

function Bell() {
  const [open, setOpen] = useState(false)
  const { data, reload } = useApi<{ items: Notif[]; unread: number }>('/notifications', { every: 120000 })
  const nav = useNavigate()
  const toast = useToast()
  const ref = useRef<HTMLDivElement>(null)
  const bellRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const h = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])
  // Escape סוגר גם כשהפוקוס מחוץ לרשימה (למשל אחרי לחיצה על המסך)
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [open])
  const click = async (n: Notif) => {
    if (!n.read) await post(`/notifications/${n.id}/read`)
    setOpen(false)
    reload()
    if (n.link) nav(n.link)
  }
  // כשל בשרת (שבת, פג תוקף, רשת) לא נבלע בשקט: מודיעים, ובכל מקרה טוענים מחדש את המונה והרשימה
  const markAll = async () => {
    try { await post('/notifications/read-all') } catch (e) { toast(errorText(e), true) }
    await reload()
  }
  return (
    // Escape סוגר את הרשימה ומחזיר את הפוקוס לפעמון (FIX72)
    <div className="bell" ref={ref} onKeyDown={(e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); bellRef.current?.focus() } }}>
      <button ref={bellRef} className="btn" onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="dialog" aria-label={T.app.notifications} title={T.app.bellHint}><Icon name="bell" /> <span className="bell-label">{T.app.notifications}</span></button>
      {!!data?.unread && <span className="dot" role="img" aria-label={T.app.unreadCount(data.unread)}>{data.unread}</span>}
      {open && (
        <div className="pop" role="dialog" aria-label={T.app.notifications}>
          <div className="row spread pop-head">
            <b>{T.app.notifications}</b>
            <button className="btn sm ghost" onClick={async () => { await markAll() }}>{T.app.markAllRead}</button>
          </div>
          {!data?.items.length && <div className="empty" style={{ margin: 12 }}>{T.app.noNotifications}</div>}
          {data?.items.slice(0, 40).map((n) => (
            <div key={n.id} className={'pi' + (n.read ? '' : ' unread')} onClick={() => click(n)}>
              <div className="row spread top">
                <span>{!n.read && <span className="sr-only">{T.app.unreadItem}, </span>}{n.urgent && <span className="tag hot">{T.app.urgent}</span>} <button className="linklike" onClick={(e) => { e.stopPropagation(); click(n) }}>{n.title}</button></span>
                <HandledButton id={n.id} needsAction={n.needs_action} handledAt={n.handled_at} onDone={reload} />
              </div>
              {n.body && <div className="faint" style={{ whiteSpace: 'pre-line' }}>{n.body}</div>}
              <div className="faint"><HDate at={n.created_at} /></div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
