// סיסמאות זמניות לכיתות אם שלמות, ודף פתקים להדפסה (U13, #454).
// הסיסמאות מגיעות מהשרת פעם אחת ונשמרות רק בזיכרון של המסך: לא ב-localStorage ולא במטמון השאילתות.
import { useEffect, useState } from 'react'
import { post } from '../api'
import { useApi } from '../hooks'
import { Empty, Field, Loading, PageHead, useAct, useOnce } from '../ui'
import { T } from '../texts'
import './studentPasswords.css'

const P = T.studentPasswords

type ClassRow = { id: number; name: string; students: number; with_active_account: number; without_active_account: number }
type Preview = { count: number; replacing: number; home_classes: string[] }
export type PasswordNote = { student_id: number; full_name: string; home_class: string | null; login: string; temp_password: string }

/** הפתקים לגזירה: פתק לכל תלמידה עם שמה, הכיתה, שם המשתמשת והסיסמה הזמנית. */
export function PasswordNotes({ notes }: { notes: PasswordNote[] }) {
  return (
    <div className="pw-notes" data-testid="pw-notes">
      {notes.map((n) => (
        <div key={n.student_id} className="pw-note">
          <div className="pw-note-title">{P.noteTitle}</div>
          <div className="pw-note-name"><b>{n.full_name}</b>{n.home_class && <span> · {n.home_class}</span>}</div>
          <div>{P.noteLogin}: <b className="num" dir="ltr">{n.login}</b></div>
          <div>{P.notePassword}: <b className="num pw-note-pass" dir="ltr">{n.temp_password}</b></div>
          <div className="pw-note-foot">{P.noteFooter}</div>
        </div>
      ))}
    </div>
  )
}

export default function StudentPasswords() {
  const { data, error, reload } = useApi<ClassRow[]>('/student-passwords/classes')
  const [picked, setPicked] = useState<number[]>([])
  const [onlyWithout, setOnlyWithout] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [notes, setNotes] = useState<PasswordNote[] | null>(null)
  const act = useAct()
  const [busy, once] = useOnce()
  const body = { home_class_ids: picked, only_without_account: onlyWithout }

  // יציאה מהמסך (רענון, סגירת הלשונית) מוחקת את הסיסמאות – אזהרה לפני כן
  useEffect(() => {
    if (!notes) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = P.leaveWarning }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [notes])

  const toggle = (id: number, on: boolean) => { setPicked(on ? [...picked, id] : picked.filter((x) => x !== id)); setPreview(null) }
  const check = async () => {
    const r = await act(() => post<Preview>('/student-passwords/preview', body))
    if (r) setPreview(r)
  }
  const create = () => once(async () => {
    if (!preview) return
    const r = await act(() => post<{ count: number; notes: PasswordNote[] }>('/student-passwords', { ...body, expected_count: preview.count }))
    setPreview(null)
    if (r) { setNotes(r.notes); reload() }
  })
  const done = () => {
    if (!window.confirm(P.leaveWarning)) return
    setNotes(null); setPicked([])
  }

  if (notes) {
    return (
      <div>
        <div className="no-print">
          <PageHead title={P.created(notes.length)}>
            <button className="btn primary" onClick={() => window.print()}>{P.print}</button>
            <button className="btn" onClick={done}>{P.done}</button>
          </PageHead>
          <div className="note" style={{ marginBottom: 14 }}>{P.onceNote}</div>
        </div>
        <PasswordNotes notes={notes} />
      </div>
    )
  }

  return (
    <div>
      <PageHead title={P.title} sub={P.sub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{P.noClasses}</Empty> : (
        <div className="stack">
          <Field as="group" label={P.pickClasses}>
            <div className="stack">
              {data.map((c) => (
                <label key={c.id} className="check">
                  <input type="checkbox" checked={picked.includes(c.id)} onChange={(e) => toggle(c.id, e.target.checked)} />
                  {' '}<b>{c.name}</b> <span className="faint">({P.classLine(c.students, c.without_active_account)})</span>
                </label>
              ))}
            </div>
          </Field>
          <div>
            <label className="check">
              <input type="checkbox" checked={onlyWithout} onChange={(e) => { setOnlyWithout(e.target.checked); setPreview(null) }} /> {P.onlyWithout}
            </label>
            <div className="faint">{P.onlyWithoutHint}</div>
          </div>
          {!preview ? (
            <div><button className="btn primary" disabled={!picked.length} onClick={check}>{P.check}</button></div>
          ) : (
            <div className="note stack" role="status">
              {preview.count ? <b>{P.confirm(preview.count, preview.replacing)}</b> : <b>{P.nobody}</b>}
              <div className="row">
                {preview.count > 0 && <button className="btn primary" disabled={busy} onClick={create}>{P.create}</button>}
                <button className="btn" onClick={() => setPreview(null)}>{P.cancel}</button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
