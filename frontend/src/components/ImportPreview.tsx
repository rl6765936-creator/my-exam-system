import { useEffect, useState } from 'react'
import { api, post } from '../api'
import { dateTime } from '../dates'
import { maskRawCell } from '../nationalId'
import { T } from '../texts'
import { StaffPager, usePaged } from './StaffUI'
import { useAct } from '../ui'
import { StudentRosterSummary } from './StudentRosterSummary'

type PreviewRow = { line: number; row: Record<string, string>; reason?: string; data?: { student?: string; name?: string; [k: string]: any } }

export type ImportView = {
  import_id: number
  /** סוג הייבוא (quiz, viewing, attendance...). השרת תמיד מחזיר */
  kind?: string
  title: string
  status: 'preview' | 'committed' | 'cancelled'
  processing?: boolean
  error?: string | null
  can_commit: boolean
  ok: PreviewRow[]
  unknown: PreviewRow[]
  duplicates: PreviewRow[]
  errors: PreviewRow[]
  /** שורות תקינות עם אזהרה (למשל "נדחה באישור" בנוכחות, ממצא F3). לא חובה: תבניות אחרות לא מחזירות */
  warnings?: PreviewRow[]
  already_imported: boolean
  already_imported_at?: string | null
}

/** כל כמה זמן בודקים אם פענוח ברקע הסתיים (מילישניות) */
export const POLL_MS = 2000

function PreviewGroup({ title, rows, tone, note, okLabel }: { title: string; rows: PreviewRow[]; tone: string; note?: string; okLabel?: string }) {
  const X = T.imports
  const paged = usePaged(rows)
  return (
    <details className="stack-sm" open={rows.length > 0 && tone !== 'ok'}>
      <summary><span className={`tag ${tone}`}>{title}: <b className="num">{rows.length}</b></span>{note && <span className="faint"> {note}</span>}</summary>
      {!rows.length ? <div className="faint">{X.none}</div> : (
        <div className="t-wrap" style={{ maxHeight: 260 }}>
          <table className="t">
            <thead><tr><th>{X.line}</th><th>{X.content}</th><th>{tone === 'ok' ? (okLabel ?? X.student) : X.reason}</th></tr></thead>
            <tbody>{paged.pageItems.map((x) => (
              <tr key={x.line}><td className="num">{x.line}</td><td>{Object.entries(x.row).map(([k, v]) => maskRawCell(k, v)).join(' | ')}</td>
                <td>{tone === 'ok' ? (x.data?.student ?? x.data?.name ?? '') : x.reason}</td></tr>
            ))}</tbody>
          </table>
          <StaffPager {...paged.pager} />
        </div>
      )}
    </details>
  )
}

/**
 * תצוגה מקדימה גנרית לכל סוג ייבוא (משימות 010, 011): תקינות, לא זוהו, כפולות ושגיאות.
 * קובץ גדול מפוענח ברקע: הרכיב בודק מחדש עד שהתצוגה מוכנה. קובץ שכבר נקלט: אזהרה, ואין כפתור שמירה.
 */
export function ImportPreview({ p, onDone, okLabel }: {
  p: ImportView
  onDone: (result?: any) => void
  /** כותרת העמודה של השורות התקינות (ברירת מחדל: "תלמידה"; בלוח המוסד: "מה ייכנס ללוח", U15) */
  okLabel?: string
}) {
  const act = useAct()
  const X = T.imports
  const [cur, setCur] = useState<ImportView>(p)
  useEffect(() => setCur(p), [p])
  useEffect(() => {
    if (!cur.processing) return
    const t = setInterval(async () => {
      try {
        setCur(await api<ImportView>(`/imports/${cur.import_id}`))
      } catch { /* ננסה שוב בבדיקה הבאה */ }
    }, POLL_MS)
    return () => clearInterval(t)
  }, [cur.processing, cur.import_id])

  const cancel = async () => {
    if (cur.status === 'preview' && !cur.processing) await post(`/imports/${cur.import_id}/cancel`).catch(() => {})
    onDone()
  }

  if (cur.processing) {
    return (
      <div className="card stack">
        <h3>{X.title(cur.title)}</h3>
        <div className="note" role="status">{X.processing}</div>
      </div>
    )
  }
  if (cur.error) {
    return (
      <div className="card stack">
        <h3>{X.title(cur.title)}</h3>
        <div className="note bad" role="alert">{cur.error}</div>
        <div className="row"><button className="btn ghost" onClick={() => onDone()}>{X.close}</button></div>
      </div>
    )
  }
  const canCommit = cur.can_commit
  // ייבוא שכבר טופל ונפתח שוב מקישור בהתראה (FIX60, החלטה 1300): אומרים את זה, ולא "תבנית לבדיקה בלבד"
  const closed = cur.status === 'preview' ? null : X.closed[cur.status]
  const previewOnly = !canCommit && !cur.already_imported && !closed
  return (
    <div className="card stack">
      <h3>{X.title(cur.title)}</h3>
      {closed && <div className="note">{closed}</div>}
      {cur.already_imported && !closed && (
        <div className="note bad" role="alert">{X.already(cur.already_imported_at ? dateTime(cur.already_imported_at) : '')}</div>
      )}
      {previewOnly && <div className="note">{X.previewOnly}</div>}
      {cur.kind === 'student_roster' && !closed && <StudentRosterSummary ok={cur.ok} errors={cur.errors.length} />}
      <PreviewGroup title={X.ok} rows={cur.ok} tone="ok" okLabel={okLabel} />
      <PreviewGroup title={X.unknown} rows={cur.unknown} tone="mark" note={canCommit ? X.unknownNote : undefined} />
      {!!cur.warnings?.length && <PreviewGroup title={X.warnings} rows={cur.warnings} tone="mark" note={X.warningsNote} />}
      <PreviewGroup title={X.duplicates} rows={cur.duplicates} tone="" />
      {cur.errors.length > 0 && <PreviewGroup title={X.errors} rows={cur.errors} tone="bad" />}
      <div className="row">
        {canCommit && <button className="btn primary" disabled={!cur.ok.length && !cur.unknown.length} onClick={async () => {
          const r = await act(() => post(`/imports/${cur.import_id}/commit`), X.saved)
          if (r) onDone(r)
        }}>{X.save}</button>}
        <button className="btn ghost" onClick={cancel}>{canCommit ? X.cancel : X.close}</button>
      </div>
    </div>
  )
}
