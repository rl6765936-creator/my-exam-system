import type { MouseEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { T } from '../texts'

/**
 * התפריט של הצוות לפי תפקיד (013): מרכזת, מזכירות, תפקיד-על, ניהול המערכת.
 * רק הסתרה – ההרשאות נבדקות בשרת, וכל קישור כאן מופיע ב-ROUTE_ROLES לאותו תפקיד (בדיקה ב-StaffNav.test.tsx).
 */
const NAV_TOS = [
  '/home', '/events/new', '/board', '/coordinator/events', '/coordinator/debts', '/coordinator/eligibility', '/coordinator/makeup-lookup',
  '/quiz-records', '/postpone', '/makeup-sessions', '/coordinator/calls', '/coordinator/settings', '/import-clashes', '/approvals',
  '/secretary/today', '/secretary/on-behalf', '/debts', '/secretary/calls', '/secretary/imports', '/secretary/queue', '/secretary/students',
  '/secretary/graduates', '/secretary/calendar', '/reports/old-debts', '/super/requests', '/admin', '/admin/settings', '/settings', '/demo',
]
/** הפריט הפעיל: ההתאמה הארוכה ביותר (כך /admin/settings לא מדליק גם את /admin), ותתי-דפים (/approvals/5) שייכים לנושא שלהם */
export function activeNavTo(pathname: string) {
  const hits = NAV_TOS.filter((t) => pathname === t || pathname.startsWith(t + '/'))
  return hits.sort((a, b) => b.length - a.length)[0]
}

export default function StaffNav({ has, homeCount }: { has: (...roles: string[]) => boolean; homeCount?: number }) {
  const { pathname } = useLocation()
  const nav = useNavigate()
  const active = activeNavTo(pathname)
  // לחיצה על פריט בסרגל תמיד מחזירה למסך הראשי של הנושא ומאפסת מצב מקומי, גם כשהכתובת זהה (App: key לפי reset)
  const go = (to: string) => (e: MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return
    e.preventDefault()
    nav(to, { state: { reset: Date.now() }, replace: pathname === to })
  }
  const L = (to: string, label: string, badge?: number) => (
    <Link to={to} onClick={go(to)} aria-current={active === to ? 'page' : undefined} className={'d-nav' + (active === to ? ' d-nav-on' : '')}>
      <span>{label}</span>
      {!!badge && <span className="count d-badge">{badge}</span>}
    </Link>
  )

  return (
    <>
      {has('coordinator') && (
        <>
          {L('/home', T.nav.home, homeCount)}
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
          {L('/coordinator/eligibility', T.makeups.eligTitle)}
          {L('/coordinator/makeup-lookup', T.makeups.lookupNav)}
          {L('/quiz-records', T.quizzes.nav)}
          {L('/postpone', T.nav.coordinator.postpones)}
          {!has('secretary') && L('/makeup-sessions', T.sessions.nav)}
          {L('/coordinator/calls', T.nav.coordinator.calls)}
          {L('/coordinator/settings', T.nav.coordinator.mySettings)}
          {!has('secretary') && L('/import-clashes', T.importClashes.nav)}
          {L('/approvals', T.approvals.nav)}
        </>
      )}
      {has('secretary') && (
        <>
          <div className="nav-sec">{T.nav.sections.secretary}</div>
          {L('/secretary/today', T.nav.secretary.today)}
          {L('/secretary/on-behalf', T.nav.secretary.onBehalf)}
          {L('/makeup-sessions', T.sessions.nav)}
          {L('/debts', T.nav.secretary.allDebts)}
          {L('/secretary/calls', T.nav.secretary.calls)}
          {L('/secretary/imports', T.nav.secretary.imports)}
          {L('/secretary/queue', T.nav.secretary.queue)}
          {L('/import-clashes', T.importClashes.nav)}
          {!has('coordinator') && L('/quiz-records', T.quizzes.nav)}
          {L('/secretary/students', T.nav.secretary.students)}
          {L('/secretary/graduates', T.nav.secretary.graduates)}
          {L('/secretary/calendar', T.nav.secretary.calendar)}
          {L('/reports/old-debts', T.nav.secretary.oldDebts)}
          {!has('coordinator') && L('/approvals', T.approvals.nav)}
        </>
      )}
      {has('super_role') && !has('secretary') && (
        <>
          <div className="nav-sec">{T.nav.sections.superView}</div>
          {!has('coordinator') && L('/quiz-records', T.quizzes.nav)}
          {L('/debts', T.nav.superView.openDebts)}
        </>
      )}
      {has('super_role') && (
        <>
          <div className="nav-sec">{T.nav.sections.admin}</div>
          {L('/super/requests', T.superRole.nav)}
          {L('/admin', T.nav.admin.users)}
          {L('/admin/settings', T.nav.admin.systemSettings)}
        </>
      )}
      <div className="nav-sec">{T.nav.sections.general}</div>
      {has('coordinator', 'secretary', 'super_role') && L('/settings', T.nav.settings)}
      {L('/demo', T.nav.demo)}
    </>
  )
}
