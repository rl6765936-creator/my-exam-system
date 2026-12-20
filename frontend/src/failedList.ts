// רשימת מי שלא עברה (U1 #184, הצעת אפיון 18.12 §4): ת"ז שהמזכירה מדביקה מהרשימה של המורה.
// הבדיקה כאן היא רק תצוגה לפני השמירה. השרת בודק שוב (attendance.enter_failed).

/** ת"ז מהטקסט: מופרדות בשורות, פסיקים או רווחים. */
export function parseNationalIds(text: string): string[] {
  return text.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean)
}

/** להשוואה: רק ספרות, בלי אפסים מובילים (כמו normalize_nid בשרת). */
export const nidKey = (nid: string) => nid.replace(/\D/g, '').replace(/^0+/, '')

export type FailedRow = { student_id: number; name: string; national_id: string; status: string }

export type FailedMatch<R extends FailedRow> = {
  matched: R[] // נכחו – יסומנו "לא עברה"
  notPresent: R[] // משתתפות שלא נכחו (נעדרה / נדחה באישור) – אי אפשר
  unknown: string[] // ת"ז שאינן של משתתפות
}

export function matchFailed<R extends FailedRow>(ids: string[], rows: R[]): FailedMatch<R> {
  const byKey = new Map(rows.map((r) => [nidKey(r.national_id), r]))
  const seen = new Set<number>()
  const out: FailedMatch<R> = { matched: [], notPresent: [], unknown: [] }
  for (const id of ids) {
    const r = byKey.get(nidKey(id))
    if (!r) {
      out.unknown.push(id)
      continue
    }
    if (seen.has(r.student_id)) continue
    seen.add(r.student_id)
    ;(r.status === 'present' ? out.matched : out.notPresent).push(r)
  }
  return out
}
