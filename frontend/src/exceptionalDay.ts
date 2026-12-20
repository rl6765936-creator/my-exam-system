// FIX36 (#289, החלטה 1060): מבחן ביום שישי רק במקרה חריג. השרת לא שומר בלי אישור מפורש (confirm_friday),
// ומחזיר saved=false עם exceptional_day. כאן שואלים את המשתמשת אם זה מקרה חריג.
import { T } from './texts'

export type ExceptionalDay = { code: string; date: string; weekday: string; message_he: string }

/** האם התשובה מהשרת מבקשת אישור "מקרה חריג". */
export function needsExceptionalConfirm(r: any): r is { saved: false; exceptional_day: ExceptionalDay } {
  return !!r && r.saved === false && !!r.exceptional_day
}

/** שאלת האישור בעברית. true = המשתמשת אישרה שזה מקרה חריג. */
export function askExceptionalDay(ex: ExceptionalDay): boolean {
  return window.confirm(T.exceptionalDay.confirm(ex.message_he))
}
