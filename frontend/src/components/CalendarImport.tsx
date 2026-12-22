import { useState } from 'react'
import { download } from '../api'
import { T } from '../texts'
import { useAct } from '../ui'
import FileUpload, { MAX_UPLOAD_MB } from './FileUpload'
import { ImportPreview, type ImportView } from './ImportPreview'

/** מבחן שכבר נקבע ביום שהייבוא יחסום (השרת מחזיר אותו בשורה התקינה, data.exams) */
export type BlockedExam = { id: number; title: string; date: string; date_text: string; owner: string }

/** כל המבחנים שבשורות התקינות, בלי כפילויות (שתי שורות יכולות לחסום אותו יום). */
export function blockedExams(p: ImportView): BlockedExam[] {
  const seen = new Map<number, BlockedExam>()
  for (const r of p.ok) {
    for (const e of ((r.data as { exams?: BlockedExam[] } | undefined)?.exams ?? [])) seen.set(e.id, e)
  }
  return [...seen.values()].sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id)
}

/**
 * ייבוא לוח המוסד מאקסל (U15, #456): תבנית להורדה, העלאה, תצוגה מקדימה ושמירה אחרי אישור.
 * לפני השמירה מוצגת רשימת המבחנים שכבר נקבעו בימים שייחסמו. הם לא זזים לבד (החלטה 1661).
 */
export default function CalendarImport({ onSaved }: { onSaved: () => void }) {
  const act = useAct()
  const C = T.calendarImport
  const [preview, setPreview] = useState<ImportView | null>(null)
  const [saved, setSaved] = useState<number | null>(null)
  const exams = preview ? blockedExams(preview) : []
  return (
    <div className="stack" style={{ marginTop: 24 }}>
      <div className="card stack-sm">
        <h2>{C.title}</h2>
        <div className="muted">{C.sub}</div>
        <div className="row wrap">
          <button className="btn sm" onClick={() => act(() => download('/imports/templates/calendar.xlsx', C.templateFile))}>{C.downloadTemplate}</button>
          <FileUpload<ImportView> path="/imports/preview" fields={{ kind: 'calendar', context: '{}' }} extensions={['.xlsx']}
            label={C.pick} hint={T.imports.hint(MAX_UPLOAD_MB)} done={T.imports.previewReady}
            onUploaded={(p) => { setSaved(null); setPreview(p) }} />
        </div>
        {saved !== null && <div className="note" role="status">{C.done(saved)}</div>}
      </div>
      {preview && exams.length > 0 && preview.status === 'preview' && (
        <div className="note bad stack-sm" role="alert">
          <b>{C.examsTitle(exams.length)}</b>
          <ul>{exams.map((e) => <li key={e.id}>{C.exam(e.title, e.date_text, e.owner)}</li>)}</ul>
          <div>{C.examsNote}</div>
        </div>
      )}
      {preview && (
        <ImportPreview p={preview} okLabel={C.okLabel} onDone={(r) => {
          setPreview(null)
          if (r) {
            setSaved(r.saved ?? 0)
            onSaved()
          }
        }} />
      )}
    </div>
  )
}
