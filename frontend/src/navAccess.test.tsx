// @vitest-environment jsdom
// כל קישור בסרגל הצד של הצוות מוביל למסך שהתפקיד של המשתמשת רשאי לפתוח (אחרת מוצגת "אין לך הרשאה למסך הזה").
import { cleanup, render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { canAccess } from './access'
import { hasRole, type Me } from './auth'
import StaffNav from './components/StaffNav'

afterEach(cleanup)

const COMBOS: string[][] = [
  ['coordinator'], ['secretary'], ['super_role'],
  ['coordinator', 'secretary'], ['secretary', 'super_role'], ['coordinator', 'super_role'], ['coordinator', 'secretary', 'super_role'],
]

describe('סרגל הצד: אין קישור למסך שהתפקיד חסום ממנו', () => {
  for (const roles of COMBOS) {
    it(roles.join(' + '), () => {
      const me = { roles } as unknown as Me
      const has = (...r: string[]) => hasRole(me, ...r)
      const { container } = render(<MemoryRouter><StaffNav has={has} /></MemoryRouter>)
      const hrefs = [...container.querySelectorAll('a[href]')].map((a) => a.getAttribute('href') as string)
      expect(hrefs.length).toBeGreaterThan(2)
      expect(hrefs.filter((h) => !canAccess(me, h))).toEqual([])
    })
  }
})
