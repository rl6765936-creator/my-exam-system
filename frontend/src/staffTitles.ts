// כותרת הדפדפן במסכי הצוות (FIX73, #362). כל מסך צוות ב-ROUTE_ROLES (access.tsx) חייב להופיע כאן (בדיקה ב-a11yStaff.test.tsx).
// הסדר קובע: נתיב קבוע לפני נתיב עם פרמטר ("/events/new" לפני "/events/:id").
import { matchPath } from 'react-router-dom'
import { T } from './texts'

export const STAFF_TITLES: Record<string, string> = {
  '/home': T.nav.home,
  '/board': T.nav.board,
  '/events/new': T.app.newEvent,
  '/events/:id/edit': T.nav.titles.eventEdit,
  '/events/:id': T.nav.titles.event,
  '/coordinator/events': T.nav.coordinator.events,
  '/coordinator/debts': T.nav.coordinator.debts,
  '/coordinator/eligibility': T.makeups.eligTitle,
  '/coordinator/makeup-lookup': T.makeups.lookupNav,
  '/coordinator/calls': T.nav.coordinator.calls,
  '/coordinator/settings': T.nav.coordinator.mySettings,
  '/postpone': T.nav.coordinator.postpones,
  '/secretary/today': T.nav.secretary.today,
  '/secretary/on-behalf': T.nav.secretary.onBehalf,
  '/secretary/calls': T.nav.secretary.calls,
  '/secretary/imports': T.nav.secretary.imports,
  '/secretary/queue': T.nav.secretary.queue,
  '/secretary/students': T.nav.secretary.students,
  '/secretary/student-passwords': T.studentPasswords.title, // U13 (#454)
  '/secretary/graduates': T.nav.secretary.graduates,
  '/secretary/calendar': T.nav.secretary.calendar,
  '/makeup-sessions': T.sessions.nav,
  '/slots/:id': T.nav.titles.slot,
  '/debts': T.nav.secretary.allDebts,
  '/reports/old-debts': T.nav.secretary.oldDebts,
  '/quiz-records': T.quizzes.nav,
  '/import-clashes': T.importClashes.nav,
  '/approvals': T.approvals.nav,
  '/approvals/:id': T.nav.titles.approval,
  '/super/requests': T.superRole.nav,
  '/admin': T.nav.admin.users,
  '/admin/settings': T.nav.admin.systemSettings,
  '/messages': T.classMessages.nav,
  '/messages/:id': T.classMessages.detailTitle,
  '/home-classes': T.homeClasses.nav,
  '/admin/staff-import': T.staffImport.title, // U14 (#455)
  '/settings': T.nav.settings,
  '/demo': T.nav.demo,
}

export function staffTitle(pathname: string): string | undefined {
  const pattern = Object.keys(STAFF_TITLES).find((p) => matchPath(p, pathname))
  return pattern && STAFF_TITLES[pattern]
}
