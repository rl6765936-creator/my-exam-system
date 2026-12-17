// @vitest-environment jsdom
// ניתוב לפי תפקיד: כל תפקיד מגיע לאזור שלו בלבד (#110).
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import appSource from './App.tsx?raw'
import { canAccess, Landing, landingPath, PUBLIC_ROUTES, RequireRole, ROUTE_ROLES } from './access'
import { AuthCtx, type Me } from './auth'
import { T } from './texts'
import { ToastProvider } from './ui'

afterEach(cleanup)

const user = (roles: string[], settings: Record<string, any> = {}) => ({ roles, settings }) as unknown as Me

const USERS: Record<string, Me> = {
  student: user(['student']),
  coordinator: user(['coordinator']),
  secretary: user(['secretary']),
  super_secretary: user(['super_secretary']),
  management: user(['management']),
}

/** אותו מבנה כמו ב-App.tsx, עם מסך מדומה לכל כתובת. */
function renderAt(me: Me, path: string) {
  const ctx = { me, loading: false, firstInYear: false, login: async () => {}, logout: () => {}, refresh: async () => {}, replaceMe: () => {}, has: () => false }
  return render(
    <AuthCtx.Provider value={ctx}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/" element={<Landing />} />
            {Object.keys(ROUTE_ROLES).map((p) => (
              <Route key={p} path={p} element={<RequireRole pattern={p}><div>מסך {p}</div></RequireRole>} />
            ))}
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </AuthCtx.Provider>,
  )
}

describe('ניתוב לפי תפקיד', () => {
  it('כל תפקיד נוחת באזור שלו', () => {
    expect(landingPath(USERS.student)).toBe('/me')
    expect(landingPath(USERS.coordinator)).toBe('/home')
    expect(landingPath(user(['coordinator'], { landing: 'board' }))).toBe('/board')
    expect(landingPath(USERS.secretary)).toBe('/secretary/today')
    expect(landingPath(USERS.super_secretary)).toBe('/secretary/today')
    expect(landingPath(USERS.management)).toBe('/board')
  })

  it('הכתובת הראשית מפנה לאזור של התפקיד', () => {
    for (const me of Object.values(USERS)) {
      renderAt(me, '/')
      expect(screen.getByText(`מסך ${landingPath(me)}`)).toBeTruthy()
      cleanup()
    }
  })

  it('תלמידה שנכנסת למסך צוות מועברת ללוח שלה, עם הודעה', async () => {
    renderAt(USERS.student, '/admin')
    expect(screen.getByText('מסך /me')).toBeTruthy()
    expect(await screen.findByText(T.access.forbidden)).toBeTruthy()
  })

  it('מרכזת לא נכנסת למסכי מזכירות או ניהול', () => {
    renderAt(USERS.coordinator, '/secretary/today')
    expect(screen.getByText('מסך /home')).toBeTruthy()
    cleanup()
    renderAt(USERS.coordinator, '/admin')
    expect(screen.getByText('מסך /home')).toBeTruthy()
  })

  it('הנהלה צופה בלוח ובאירוע, אבל לא יוצרת ולא עורכת', () => {
    renderAt(USERS.management, '/events/12')
    expect(screen.getByText('מסך /events/:id')).toBeTruthy()
    cleanup()
    renderAt(USERS.management, '/events/new')
    expect(screen.getByText('מסך /board')).toBeTruthy()
    cleanup()
    renderAt(USERS.management, '/events/12/edit')
    expect(screen.getByText('מסך /board')).toBeTruthy()
  })

  it('מזכירת-על נחשבת גם מזכירה, ורק היא מנהלת משתמשות', () => {
    renderAt(USERS.super_secretary, '/secretary/today')
    expect(screen.getByText('מסך /secretary/today')).toBeTruthy()
    cleanup()
    renderAt(USERS.super_secretary, '/admin')
    expect(screen.getByText('מסך /admin')).toBeTruthy()
    cleanup()
    renderAt(USERS.secretary, '/admin')
    expect(screen.getByText('מסך /secretary/today')).toBeTruthy()
  })

  it('צוות לא נכנס למסכי התלמידה', () => {
    for (const role of ['coordinator', 'secretary', 'management']) {
      expect(canAccess(USERS[role], '/me')).toBe(false)
      expect(canAccess(USERS[role], '/me/makeups')).toBe(false)
    }
    expect(canAccess(USERS.student, '/me/makeups?renew=3')).toBe(true)
  })

  it('כל תפקיד נכנס לכל המסכים שבאזור שלו', () => {
    for (const [pattern, roles] of Object.entries(ROUTE_ROLES)) {
      const path = pattern.replace(':id', '1')
      for (const [role, me] of Object.entries(USERS)) {
        const expected = roles.includes(role as never) || (role === 'super_secretary' && roles.includes('secretary'))
        expect(canAccess(me, path), `${role} ${path}`).toBe(expected)
      }
    }
  })

  it('מסכים בלי התחברות (שכחתי סיסמה, איפוס) רק לפני הכניסה, ולא בתוך המעטפת', () => {
    const before = appSource.slice(appSource.indexOf('{!me ? ('), appSource.indexOf('<Shell>'))
    for (const p of PUBLIC_ROUTES) {
      expect(before).toContain(`<Route path="${p}"`)
      expect(ROUTE_ROLES[p]).toBeUndefined()
    }
  })

  it('כתובת שלא מופיעה בטבלה חסומה לכולן', () => {
    for (const me of Object.values(USERS)) expect(canAccess(me, '/no-such-page')).toBe(false)
  })

  it('כל מסך ב-App.tsx עטוף בשמירה על תפקיד, ומופיע בטבלת ההרשאות', () => {
    const paths = [...appSource.matchAll(/<Route path="([^"]+)"/g)].map((m) => m[1]).filter((p) => p !== '/' && p !== '*' && !PUBLIC_ROUTES.includes(p))
    expect(paths.length).toBeGreaterThan(20)
    for (const p of paths) {
      expect(ROUTE_ROLES[p], p).toBeTruthy()
      expect(appSource).toContain(`<Route path="${p}" element={<RequireRole pattern="${p}">`)
    }
    expect(new Set(paths)).toEqual(new Set(Object.keys(ROUTE_ROLES)))
  })
})
