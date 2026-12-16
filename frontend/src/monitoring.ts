// ניטור שגיאות בלקוח (Sentry, אפיון טכנולוגי §12). פעיל רק כש-VITE_SENTRY_DSN מוגדר בזמן הבנייה.
// שגיאות שלא נתפסו ודחיות של Promise נשלחות אוטומטית. לא נשלחים פרטים אישיים (ת"ז, טלפונים, תוצאות).
import * as Sentry from '@sentry/react'

const env = import.meta.env as Record<string, string | undefined>
const dsn = env.VITE_SENTRY_DSN

if (dsn) {
  Sentry.init({
    dsn,
    environment: env.VITE_APP_ENV || 'local',
    release: env.VITE_RELEASE || undefined,
    dataCollection: { userInfo: false, cookies: false, httpBodies: [], urlQueryParams: false },
    tracesSampleRate: 0,
    beforeSend(event) {
      // משאירים רק מזהה פנימי של המשתמשת; בלי גוף בקשות, עוגיות או מחרוזות שאילתה
      if (event.user) event.user = event.user.id ? { id: event.user.id } : {}
      if (event.request) {
        delete event.request.data
        delete event.request.cookies
        delete event.request.query_string
      }
      return event
    },
  })
}

export const monitoringEnabled = Boolean(dsn)
