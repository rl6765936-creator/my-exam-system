// @vitest-environment jsdom
// מעטפת הצוות (013): כל תפקיד רואה את התפריט שלו, וכל קישור בו פתוח לתפקיד בטבלת ההרשאות.
import { cleanup, render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { canAccess } from '../access'
import { hasRole, type Me } from '../auth'
import { T } from '../texts'
import StaffNav from './StaffNav'

afterEach(cleanup)

const user = (roles: string[]) => ({ roles, settings: {} }) as unknown as Me

function links(me: Me, homeCount?: number) {
  const { container } = render(
    <MemoryRouter>
      <StaffNav has={(...r) => hasRole(me, ...r)} homeCount={homeCount} />
    </MemoryRouter>,
  )
  const hrefs = Array.from(container.querySelectorAll('a')).map((a) => a.getAttribute('href')!)
  const sections = Array.from(container.querySelectorAll('.nav-sec')).map((d) => d.textContent)
  return { hrefs, sections, container }
}

describe('תפריט הצוות לפי תפקיד', () => {
  it('מרכזת רואה מסך בית עם מונה, אירוע חדש ואת אזור ההתמחות, בלי מזכירות וניהול', () => {
    const { hrefs, sections, container } = links(user(['coordinator']), 3)
    expect(hrefs).toEqual(expect.arrayContaining(['/home', '/events/new', '/board', '/coordinator/events', '/coordinator/debts', '/postpone', '/makeup-sessions', '/settings']))
    expect(hrefs.some((h) => h.startsWith('/secretary') || h === '/admin')).toBe(false)
    expect(sections).toContain(T.nav.sections.coordinator)
    expect(sections).not.toContain(T.nav.sections.secretary)
    expect(container.querySelector('a[href="/home"] .count')?.textContent).toBe('3')
  })

  it('מזכירה רואה את אזור המזכירות, בלי מסך הבית של המרכזת ובלי ניהול משתמשות', () => {
    const { hrefs, sections } = links(user(['secretary']))
    expect(hrefs).toEqual(expect.arrayContaining(['/secretary/today', '/secretary/assignments', '/makeup-sessions', '/secretary/imports', '/events/new', '/board']))
    expect(hrefs).not.toContain('/home')
    expect(hrefs).not.toContain('/admin')
    expect(hrefs).not.toContain('/admin/settings')
    expect(hrefs.some((h) => h.startsWith('/coordinator'))).toBe(false)
    expect(sections).toContain(T.nav.sections.secretary)
  })

  it('מזכירת-על רואה גם את ניהול המשתמשות ואת הגדרות המערכת', () => {
    const { hrefs } = links(user(['super_secretary']))
    expect(hrefs).toContain('/secretary/today')
    expect(hrefs).toContain('/admin')
    expect(hrefs).toContain('/admin/settings')
  })

  it('הנהלה רואה לוח ודוחות, בלי אירוע חדש', () => {
    const { hrefs } = links(user(['management']))
    expect(hrefs).toEqual(expect.arrayContaining(['/board', '/reports/missing', '/debts']))
    expect(hrefs).not.toContain('/events/new')
    expect(hrefs.some((h) => h.startsWith('/secretary') || h.startsWith('/coordinator'))).toBe(false)
  })

  it('כל קישור בתפריט פתוח לתפקיד לפי ROUTE_ROLES', () => {
    for (const roles of [['coordinator'], ['secretary'], ['super_secretary'], ['management'], ['coordinator', 'secretary']]) {
      const me = user(roles)
      const { hrefs } = links(me)
      for (const h of hrefs) expect(canAccess(me, h), `${roles} ${h}`).toBe(true)
      cleanup()
    }
  })

  it('"בחנים וצפייה" (052) מופיע פעם אחת לכל תפקיד בצוות, גם למי שמחזיקה כמה תפקידים', () => {
    for (const roles of [['coordinator'], ['secretary'], ['management'], ['coordinator', 'secretary'], ['secretary', 'management']]) {
      const { hrefs } = links(user(roles))
      expect(hrefs.filter((h) => h === '/quiz-records')).toHaveLength(1)
      cleanup()
    }
  })
})
