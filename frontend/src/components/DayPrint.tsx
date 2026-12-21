// הדפסה ליום ההשלמה (U8, #447): רשימת נוכחות, שלט לדלת ומדבקות שמות בקובץ PDF אחד.
// השרת: POST/GET /makeup-sessions/{id}/day-print (משימת רקע pdf.day_print), וההורדה דרך /files/{id}/url.
import { useEffect, useRef, useState } from 'react'
import { api, downloadFile, post } from '../api'
import { T } from '../texts'
import { Icon, Modal, useAct } from '../ui'
import { kitPending, type KitStatus } from './SessionResults'

const D = T.dayPrint

export const DAY_PARTS = ['attendance', 'signs', 'labels'] as const
export type DayPart = (typeof DAY_PARTS)[number]
export type DayPrintStatus = KitStatus & { parts?: DayPart[] | null }

/** החלקים לשליחה, בסדר הקבוע של הקובץ. מיוצא לבדיקה. */
export const orderedParts = (chosen: Set<DayPart>) => DAY_PARTS.filter((p) => chosen.has(p))

/** כפתור במסך מועד ההשלמה, וחלונית לבחירת מה להדפיס (כברירת מחדל: הכול). */
export function DayPrintButton({ sessionId }: { sessionId: number }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)}><Icon name="print" /> {D.button}</button>
      {open && <DayPrintDialog sessionId={sessionId} onClose={() => setOpen(false)} />}
    </>
  )
}

export function DayPrintDialog({ sessionId, onClose }: { sessionId: number; onClose: () => void }) {
  const act = useAct()
  const [chosen, setChosen] = useState<Set<DayPart>>(() => new Set(DAY_PARTS))
  const [run, setRun] = useState<DayPrintStatus | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const poll = async () => {
    const r = await act(() => api<DayPrintStatus>(`/makeup-sessions/${sessionId}/day-print`))
    if (r) setRun(r)
    if (r && kitPending(r)) timer.current = window.setTimeout(poll, 2000)
  }
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const start = async () => {
    const r = await act(() => post<DayPrintStatus>(`/makeup-sessions/${sessionId}/day-print`, { parts: orderedParts(chosen) }))
    if (r) { setRun(r); window.clearTimeout(timer.current); timer.current = window.setTimeout(poll, 1500) }
  }
  const toggle = (p: DayPart, on: boolean) => {
    const next = new Set(chosen)
    if (on) next.add(p)
    else next.delete(p)
    setChosen(next)
    setRun(null)
  }
  const busy = kitPending(run)
  return (
    <Modal title={D.title} onClose={onClose}>
      <p>{D.intro}</p>
      <div className="stack-sm">
        {DAY_PARTS.map((p) => (
          <label key={p} className="check">
            <input type="checkbox" checked={chosen.has(p)} disabled={busy} onChange={(e) => toggle(p, e.target.checked)} />{' '}
            <b>{D.parts[p]}</b> <span className="faint">{D.hints[p]}</span>
          </label>
        ))}
      </div>
      {chosen.size === 0 && <div className="faint" role="alert">{D.pickOne}</div>}
      <div className="row wrap" style={{ gap: 6, marginTop: 12 }}>
        <button className="btn primary" disabled={busy || chosen.size === 0} onClick={start}><Icon name="print" /> {busy ? D.busy : D.start}</button>
        {run?.status === 'ok' && run.file && (
          <>
            <button className="btn" onClick={() => act(() => downloadFile(run.file!.id))}>{D.download}</button>
            {run.examinees != null && <span className="tag">{D.ready(run.examinees)}</span>}
          </>
        )}
        {run?.status === 'failed' && <span className="tag bad">{run.error ?? D.failed}</span>}
        <button className="btn ghost" onClick={onClose}>{D.close}</button>
      </div>
    </Modal>
  )
}
