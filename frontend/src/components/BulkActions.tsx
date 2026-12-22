// פעולות על הרבה פריטים בבת אחת (U9, #448): רכיב משותף לכל רשימות הצוות.
// - useSelection: מה נבחר. הבחירה נחתכת תמיד עם השורות שמוצגות עכשיו, כך שמה שיצא מהסינון לא נשלח.
// - SelectAllBox / SelectBox: תיבות הסימון בכותרת ובכל שורה.
// - BulkBar: פס הפעולות שמופיע כשנבחר משהו ("נבחרו 12"), עם "בחירת כל ה-X שמתאימות לסינון".
// - runBulk: שליחה במנות של עד 200 (המגבלה בשרת, services/bulk.LIMIT) ואיחוד הסיכום.
// - BulkSummary: "10 אושרו, 2 לא אושרו", ולכל אחת שנכשלה – הסיבה מהשרת.
// העיצוב בקובץ BulkActions.css, כדי שעיצוב המסכים עצמם יוכל להשתנות בלי לגעת ברכיב.
import { useMemo, useState, type ReactNode } from 'react'
import { post } from '../api'
import { T } from '../texts'
import { Modal } from '../ui'
import './BulkActions.css'

const B = T.bulk
export const BULK_LIMIT = 200

export type BulkResult = { id: number; ok: boolean; reason: string | null; [k: string]: unknown }
export type BulkSummaryData = { done: number; failed: number; results: BulkResult[] }

export type Selection = {
  ids: number[]
  count: number
  has: (id: number) => boolean
  toggle: (id: number, on: boolean) => void
  set: (ids: number[]) => void
  clear: () => void
}

/** הבחירה ברשימה. visible – המזהים של השורות שמוצגות עכשיו (אחרי סינון); רק הם נחשבים נבחרים. */
export function useSelection(visible: number[]): Selection {
  const [picked, setPicked] = useState<number[]>([])
  const ids = useMemo(() => {
    const vis = new Set(visible)
    return picked.filter((x) => vis.has(x))
  }, [picked, visible])
  return {
    ids,
    count: ids.length,
    has: (id) => ids.includes(id),
    toggle: (id, on) => setPicked((p) => (on ? (p.includes(id) ? p : [...p, id]) : p.filter((x) => x !== id))),
    set: (next) => setPicked([...new Set(next)]),
    clear: () => setPicked([]),
  }
}

/** תיבת "בחירת הכול" בכותרת הטבלה: מסמנת או מנקה את כל השורות שמוצגות. חלקית – מסומנת כ"מעורבת". */
export function SelectAllBox({ sel, ids, label = B.selectAll }: { sel: Selection; ids: number[]; label?: string }) {
  const all = ids.length > 0 && ids.every((id) => sel.has(id))
  const some = !all && ids.some((id) => sel.has(id))
  return (
    <input type="checkbox" className="bulk-check" aria-label={label} checked={all} disabled={!ids.length}
      ref={(el) => { if (el) el.indeterminate = some }}
      onChange={(e) => (e.target.checked ? sel.set([...sel.ids, ...ids]) : sel.set(sel.ids.filter((x) => !ids.includes(x))))} />
  )
}

export function SelectBox({ sel, id, name, label }: { sel: Selection; id: number; name: string; label?: string }) {
  return <input type="checkbox" className="bulk-check" aria-label={label ?? B.select(name)} checked={sel.has(id)}
    onChange={(e) => sel.toggle(id, e.target.checked)} />
}

/** פס הפעולות. מוצג רק כשנבחר משהו. matching – כל המזהים שמתאימים לסינון (לכפתור "בחירת כל ה-X"). */
export function BulkBar({ sel, matching, children, busy }: { sel: Selection; matching: number[]; children: ReactNode; busy?: boolean }) {
  if (!sel.count) return null
  const more = matching.length > sel.count
  return (
    <div className="bulk-bar" role="region" aria-label={B.bar}>
      <b className="bulk-count" aria-live="polite">{B.selected(sel.count)}</b>
      {more && <button type="button" className="btn sm ghost" onClick={() => sel.set(matching)}>{B.selectAllMatching(matching.length)}</button>}
      <button type="button" className="btn sm ghost" onClick={sel.clear}>{B.clear}</button>
      <span className="bulk-actions">{busy ? <span className="faint">{B.working}</span> : children}</span>
    </div>
  )
}

/** שליחת פעולה מרוכזת: במנות של BULK_LIMIT, וסיכום אחד לכל המנות. שגיאה של בקשה שלמה (הרשאה, קלט) נזרקת. */
export async function runBulk(path: string, ids: number[], body: Record<string, unknown>): Promise<BulkSummaryData> {
  const out: BulkSummaryData = { done: 0, failed: 0, results: [] }
  for (let i = 0; i < ids.length; i += BULK_LIMIT) {
    const r = await post<BulkSummaryData>(path, { ...body, ids: ids.slice(i, i + BULK_LIMIT) })
    out.done += r.done
    out.failed += r.failed
    out.results.push(...r.results)
  }
  return out
}

/** הסיכום אחרי פעולה: שורת מספרים, ולכל פריט שנכשל – השם והסיבה. */
export function BulkSummary({ summary, line, names, onClose }: {
  summary: BulkSummaryData; line: (ok: number, bad: number) => string; names: Record<number, string>; onClose: () => void
}) {
  const failed = summary.results.filter((r) => !r.ok)
  return (
    <Modal title={B.summaryTitle} onClose={onClose}>
      <div className="stack-sm">
        <div className="bulk-summary-line" role="status">{line(summary.done, summary.failed)}</div>
        {failed.length > 0 && (
          <>
            <div className="faint">{B.failedTitle}</div>
            <ul className="bulk-failed">
              {failed.map((r) => <li key={r.id}><b>{names[r.id] ?? B.unknown(r.id)}</b>: {r.reason}</li>)}
            </ul>
          </>
        )}
        <div className="row"><button className="btn sm primary" onClick={onClose}>{B.close}</button></div>
      </div>
    </Modal>
  )
}
