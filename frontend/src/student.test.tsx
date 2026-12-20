// @vitest-environment jsdom
// אזור אישי בסיסי לתלמידה (#13): תפריט, חסימת תפקידים אחרים, RTL ומחשב בלבד, ניתוק אחרי חוסר פעילות.
import { renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import indexHtml from '../index.html?raw'
import css from './styles.css?raw'
import { canAccess, landingPath, ROUTE_ROLES } from './access'
import type { Me } from './auth'
import { useIdleLogout } from './idle'
import { STUDENT_NAV } from './studentNav'

const user = (roles: string[]) => ({ roles, settings: {} }) as unknown as Me
const OTHERS = ['coordinator', 'secretary', 'super_secretary', 'management']

describe('תפריט התלמידה', () => {
  it('תלמידה נוחתת במסך הבית שלה, שהוא הפריט הראשון בתפריט', () => {
    expect(landingPath(user(['student']))).toBe('/me')
    expect(STUDENT_NAV[0].to).toBe('/me')
  })

  it('יש קישור ל"הלוח שלי", "ההשלמות שלי" ו"הבקשות שלי", ובלי "החוסרים שלי"', () => {
    const labels = STUDENT_NAV.map((n) => n.label)
    for (const l of ['הלוח שלי', 'ההשלמות שלי', 'הבקשות שלי']) expect(labels).toContain(l)
    expect(labels).not.toContain('החוסרים שלי')
  })

  it('כל מסך בתפריט פתוח לתלמידה בלבד', () => {
    for (const { to } of STUDENT_NAV) {
      expect(ROUTE_ROLES[to]).toEqual(['student'])
      expect(canAccess(user(['student']), to)).toBe(true)
      for (const r of OTHERS) expect(canAccess(user([r]), to)).toBe(false)
    }
  })
})

describe('מחשב בלבד, RTL, גופן גדול (אפיון טכנולוגי §11.3)', () => {
  it('האפליקציה כולה בעברית מימין לשמאל', () => {
    expect(indexHtml).toMatch(/<html[^>]*lang="he"[^>]*dir="rtl"/)
  })
  it('רוחב מינימלי 1280px וגופן בסיס של 16px לפחות', () => {
    const body = css.match(/\nbody \{([^}]*)\}/)![1]
    expect(body).toMatch(/min-width:\s*1280px/)
    expect(Number(body.match(/font-size:\s*(\d+)px/)![1])).toBeGreaterThanOrEqual(16)
  })
})

describe('ניתוק אחרי חוסר פעילות', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('מנתק אחרי הזמן שהוגדר', () => {
    const out = vi.fn()
    renderHook(() => useIdleLogout(30, out))
    vi.advanceTimersByTime(30 * 60_000 - 1)
    expect(out).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(out).toHaveBeenCalledOnce()
  })

  it('פעילות של עכבר או מקלדת מאפסת את הספירה', () => {
    const out = vi.fn()
    renderHook(() => useIdleLogout(30, out))
    vi.advanceTimersByTime(20 * 60_000)
    window.dispatchEvent(new KeyboardEvent('keydown'))
    vi.advanceTimersByTime(20 * 60_000)
    expect(out).not.toHaveBeenCalled()
    vi.advanceTimersByTime(10 * 60_000)
    expect(out).toHaveBeenCalledOnce()
  })

  it('בלי משך זמן (צוות, או 0 בהגדרות) אין ניתוק', () => {
    const out = vi.fn()
    renderHook(() => useIdleLogout(null, out))
    renderHook(() => useIdleLogout(0, out))
    vi.advanceTimersByTime(24 * 60 * 60_000)
    expect(out).not.toHaveBeenCalled()
  })
})
