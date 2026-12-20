// @vitest-environment jsdom
// FIX36 (#289, החלטה 1060): מבחן ביום שישי רק במקרה חריג – זיהוי התשובה מהשרת ושאלת האישור בעברית
import { afterEach, describe, expect, it, vi } from 'vitest'
import { askExceptionalDay, needsExceptionalConfirm } from './exceptionalDay'
import { T } from './texts'

const EX = { code: 'exceptional_day', date: '2027-01-08', weekday: 'שישי', message_he: 'יום שישי, 8.1.2027: מבחן ביום שישי נקבע רק במקרה חריג' }

afterEach(() => vi.unstubAllGlobals())

describe('מבחן ביום שישי – מקרה חריג', () => {
  it('מזהה תשובה שמבקשת אישור, ולא תשובה רגילה', () => {
    expect(needsExceptionalConfirm({ saved: false, exceptional_day: EX })).toBe(true)
    expect(needsExceptionalConfirm({ saved: false, has_clash: true })).toBe(false)
    expect(needsExceptionalConfirm({ saved: true })).toBe(false)
    expect(needsExceptionalConfirm(null)).toBe(false)
  })

  it('שואלת בעברית עם ההודעה מהשרת, ומחזירה את תשובת המשתמשת', () => {
    const confirm = vi.fn().mockReturnValueOnce(true).mockReturnValueOnce(false)
    vi.stubGlobal('confirm', confirm)
    expect(askExceptionalDay(EX)).toBe(true)
    expect(askExceptionalDay(EX)).toBe(false)
    expect(confirm).toHaveBeenCalledWith(T.exceptionalDay.confirm(EX.message_he))
    expect(T.exceptionalDay.confirm(EX.message_he)).toContain('מקרה חריג')
  })
})
