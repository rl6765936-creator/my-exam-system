// @vitest-environment jsdom
// מעטפת הצוות (013): כל תפקיד רואה את התפריט שלו, וכל קישור בו פתוח לתפקיד בטבלת ההרשאות.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { canAccess } from '../access'
import { hasRole, type Me } from '../auth'
import { T } from '../texts'
import StaffNav, { activeNavTo } from './StaffNav'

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
    expect(container.querySelector('a[href="/approvals"] .count')?.textContent).toBe('3')
  })

  it('V6: חמישה פריטים ראשיים למרכזת, ו"עוד" מתקפל שמכיל את השאר (נסתר עד פתיחה, נפתח מעצמו במסך שבתוכו)', () => {
    const { container } = links(user(['coordinator']), 8)
    const top = Array.from(container.children).filter((c) => c.tagName === 'A').map((a) => a.getAttribute('href'))
    expect(top).toEqual(['/home', '/approvals', '/coordinator/events', '/board', '/coordinator/debts'])
    const more = container.querySelector('#d-nav-more-list') as HTMLElement
    expect(more.hidden).toBe(true)
    expect(more.querySelector('a[href="/postpone"]')).not.toBeNull()
    fireEvent.click(screen.getByRole('button', { name: new RegExp(T.nav.main.more) }))
    expect(more.hidden).toBe(false)
    cleanup()
    const { container: c2 } = render(<MemoryRouter initialEntries={['/postpone']}><StaffNav has={(...r) => hasRole(user(['coordinator']), ...r)} /></MemoryRouter>)
    expect((c2.querySelector('#d-nav-more-list') as HTMLElement).hidden).toBe(false)
  })

  it('מזכירה רואה את אזור המזכירות, בלי מסך הבית של המרכזת ובלי ניהול משתמשות', () => {
    const { hrefs, sections } = links(user(['secretary']))
    expect(hrefs).toEqual(expect.arrayContaining(['/secretary/today', '/makeup-sessions', '/secretary/imports', '/events/new', '/board']))
    expect(hrefs).not.toContain('/home')
    expect(hrefs).not.toContain('/admin')
    expect(hrefs).not.toContain('/admin/settings')
    expect(hrefs.some((h) => h.startsWith('/coordinator'))).toBe(false)
    expect(sections).toContain(T.nav.sections.secretary)
  })

  it('מזכירה עם תפקיד-על רואה גם את ניהול המשתמשות ואת הגדרות המערכת', () => {
    const { hrefs } = links(user(['secretary', 'super_role']))
    expect(hrefs).toContain('/secretary/today')
    expect(hrefs).toContain('/admin')
    expect(hrefs).toContain('/admin/settings')
  })

  it('תפקיד-על רואה לוח, חובות ואישור במקום מרכזת, בלי אירוע חדש ובלי מזכירות', () => {
    const { hrefs } = links(user(['super_role']))
    expect(hrefs).toEqual(expect.arrayContaining(['/board', '/debts', '/super/requests', '/admin', '/admin/settings']))
    expect(hrefs).not.toContain('/events/new')
    expect(hrefs.some((h) => h.startsWith('/secretary') || h.startsWith('/coordinator'))).toBe(false)
  })

  it('כל קישור בתפריט פתוח לתפקיד לפי ROUTE_ROLES', () => {
    for (const roles of [['coordinator'], ['secretary'], ['secretary', 'super_role'], ['super_role'], ['coordinator', 'secretary']]) {
      const me = user(roles)
      const { hrefs } = links(me)
      for (const h of hrefs) expect(canAccess(me, h), `${roles} ${h}`).toBe(true)
      cleanup()
    }
  })

  it('"בחנים וצפייה" (052) מופיע פעם אחת לכל תפקיד בצוות, גם למי שמחזיקה כמה תפקידים', () => {
    for (const roles of [['coordinator'], ['secretary'], ['super_role'], ['coordinator', 'secretary'], ['secretary', 'super_role']]) {
      const { hrefs } = links(user(roles))
      expect(hrefs.filter((h) => h === '/quiz-records')).toHaveLength(1)
      cleanup()
    }
  })

  it('ההדגשה הפעילה רק של הפריט הנכון: /admin/settings לא מדליק גם את /admin; תת-דף שייך לנושא שלו', () => {
    expect(activeNavTo('/admin/settings')).toBe('/admin/settings')
    expect(activeNavTo('/admin')).toBe('/admin')
    expect(activeNavTo('/approvals/5')).toBe('/approvals')
    expect(activeNavTo('/events/7')).toBeUndefined()
  })

  it('לחיצה על הפריט הפעיל בסרגל מחזירה למסך הראשי של הנושא ומאפסת מצב (state.reset)', () => {
    const me = user(['secretary', 'super_role'])
    let seen: { search: string; state: any } = { search: '', state: null }
    const Spy = () => { const l = useLocation(); seen = { search: l.search, state: l.state }; return null }
    render(
      <MemoryRouter initialEntries={['/admin?tab=x']}>
        <StaffNav has={(...r) => hasRole(me, ...r)} />
        <Routes><Route path="*" element={<Spy />} /></Routes>
      </MemoryRouter>,
    )
    expect(seen.search).toBe('?tab=x')
    fireEvent.click(screen.getByText(T.nav.admin.users))
    expect(seen.search).toBe('')
    expect(typeof seen.state?.reset).toBe('number')
  })
})
