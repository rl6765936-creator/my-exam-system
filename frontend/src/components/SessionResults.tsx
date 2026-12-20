// תוצאות מועד השלמה והפקת ערכת PDF (M5, #158). השרת: /makeup-sessions/{id}/results, /results/{rid}/correct, /kit.
// הזנה לפי ת"ז (או לפי שורה), תיקון עם נימוק, והפקת הערכה כמשימת רקע (בקשה, המתנה, הורדה).
import { useEffect, useRef, useState } from 'react'
import { ApiError, api, downloadFile, errorText, post } from '../api'
import { T } from '../texts'
import { Field, Icon, Modal, ReasonBox, useAct, useOnce, useToast } from '../ui'

const R = T.sessions.results

export type ResultCode = 'passed' | 'failed' | 'no_show'
export type RowError = { row: number; message: string }
export type KitStatus = { status: 'none' | 'queued' | 'running' | 'ok' | 'failed' | 'skipped'; file: { id: number; name: string } | null; examinees?: number | null; error?: string | null }

export const RESULT_LABEL: Record<ResultCode, string> = { passed: R.passed, failed: R.failed, no_show: R.noShow }

/** שגיאות לפי שורה מתשובת הזנה שנכשלה (details.errors), אחרת רשימה ריקה. מיוצא לבדיקה. */
export function rowErrors(e: unknown): RowError[] {
  if (!(e instanceof ApiError)) return []
  const d = e.details as { errors?: RowError[] } | null
  return Array.isArray(d?.errors) ? d.errors : []
}

/** הערכה מוכנה להורדה, או עדיין בהפקה (צריך להמשיך לשאול). מיוצא לבדיקה. */
export const kitPending = (s: KitStatus | null) => !!s && (s.status === 'queued' || s.status === 'running')

/** שורה בהזנה לפי ת"ז. המבחן נדרש רק כשלתלמידה יש כמה מבחנים באותו מועד (FIX67). */
export type ByIdRow = { national_id: string; result: ResultCode; reason: string; event_id?: number | null }

/** תוצאה שנשלחת לשרת: שורה שמזוהה לפי ת"ז, ולפי הצורך גם לפי המבחן. סיבה רק ל"לא הגיעה". */
export function entryBody(rows: ByIdRow[]) {
  return { items: rows.map((r) => ({ national_id: r.national_id.trim(), result: r.result, reason: r.result === 'no_show' ? r.reason.trim() || null : null, ...(r.event_id ? { event_id: r.event_id } : {}) })) }
}

type Examinee = { request_id: number; student: string; status: string; result?: ResultCode | null; correctable?: boolean }

/** כפתורי תוצאה בשורת נבחנת: עברה / לא עברה / לא הגיעה (עם סיבה), ותיקון של תוצאה שכבר הוזנה. */
export function ResultActions({ sessionId, x, open, onDone }: { sessionId: number; x: Examinee; open: boolean; onDone: () => void }) {
  const act = useAct()
  const [dialog, setDialog] = useState<'no_show' | 'correct' | null>(null)
  const [busy, once] = useOnce()  // לחיצה כפולה שולחת פעם אחת (FIX67)
  const send = (result: ResultCode, reason?: string) => once(async () => {
    const r = await act(() => post(`/makeup-sessions/${sessionId}/results`, { items: [{ request_id: x.request_id, result, reason: reason ?? null }] }), R.saved)
    if (r) { setDialog(null); onDone() }
  })
  if (x.status === 'placed') {
    return (
      <>
        <button className="btn sm" disabled={!open || busy} onClick={() => send('passed')}>{R.passed}</button>{' '}
        <button className="btn sm" disabled={!open || busy} onClick={() => send('failed')}>{R.failed}</button>{' '}
        <button className="btn sm" disabled={!open || busy} onClick={() => setDialog('no_show')}>{R.noShow}</button>
        {dialog === 'no_show' && (
          <Modal title={R.noShowTitle(x.student)} onClose={() => setDialog(null)}>
            <ReasonBox label={R.noShowReason} sendText={R.save} onCancel={() => setDialog(null)} onSend={(t) => send('no_show', t)} />
          </Modal>
        )}
      </>
    )
  }
  if (!x.correctable) return null
  return (
    <>
      <button className="btn sm ghost" onClick={() => setDialog('correct')}>{R.correct}</button>
      {dialog === 'correct' && <CorrectModal sessionId={sessionId} x={x} onClose={() => setDialog(null)} onDone={() => { setDialog(null); onDone() }} />}
    </>
  )
}

function CorrectModal({ sessionId, x, onClose, onDone }: { sessionId: number; x: Examinee; onClose: () => void; onDone: () => void }) {
  const act = useAct()
  const options = (['passed', 'failed', 'no_show'] as ResultCode[]).filter((c) => c !== x.result)
  const [result, setResult] = useState<ResultCode>(options[0])
  const [reason, setReason] = useState('')
  const [busy, once] = useOnce()
  const save = () => once(async () => {
    const r = await act(() => post(`/makeup-sessions/${sessionId}/results/${x.request_id}/correct`, { result, reason: reason.trim() }), R.corrected)
    if (r) onDone()
  })
  return (
    <Modal title={R.correctTitle(x.student)} onClose={onClose}>
      <div className="note">{R.correctNote}</div>
      <div className="stack-sm">
        <Field label={R.rightResult}>
          <select value={result} onChange={(e) => setResult(e.target.value as ResultCode)}>
            {options.map((c) => <option key={c} value={c}>{RESULT_LABEL[c]}</option>)}
          </select>
        </Field>
        <Field label={R.correctReason}>
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <div className="row">
          <button className="btn sm primary" disabled={!reason.trim() || busy} onClick={save}>{R.correctSave}</button>
          <button className="btn sm ghost" onClick={onClose}>{T.sessions.resultsCancel}</button>
        </div>
      </div>
    </Modal>
  )
}

/** הזנת כמה תוצאות לפי ת"ז (ייתכנו שתי תלמידות עם אותו שם). הכול או כלום; שגיאות מוצגות לפי שורה.
 *  מבחן (לא חובה): לתלמידה שיש לה כמה מבחנים באותו מועד, כמו שהשרת מבקש (FIX67). */
export function ResultsByIdCard({ sessionId, open, onDone, events = [] }: { sessionId: number; open: boolean; onDone: () => void; events?: { id: number; title: string }[] }) {
  const toast = useToast()
  const [rows, setRows] = useState<ByIdRow[]>([])
  const [nid, setNid] = useState('')
  const [result, setResult] = useState<ResultCode>('passed')
  const [reason, setReason] = useState('')
  const [eventId, setEventId] = useState('')
  const [errors, setErrors] = useState<RowError[]>([])
  const [busy, once] = useOnce()
  const eventTitle = (id?: number | null) => events.find((e) => e.id === id)?.title ?? ''
  const add = () => {
    setRows([...rows, { national_id: nid, result, reason, event_id: eventId ? Number(eventId) : null }])
    setNid(''); setReason(''); setEventId(''); setErrors([])
  }
  const save = () => once(async () => {
    try {
      await post(`/makeup-sessions/${sessionId}/results`, entryBody(rows))
      setRows([]); setErrors([])
      toast(R.saved)
      onDone()
    } catch (e) {
      const errs = rowErrors(e)
      setErrors(errs)
      if (!errs.length) toast(errorText(e), true)
    }
  })
  return (
    <div className="card flat stack-sm">
      <b>{R.byIdTitle}</b>
      {!open && <div className="faint">{R.notYet}</div>}
      <div className="row wrap">
        <Field label={R.nid}><input value={nid} onChange={(e) => setNid(e.target.value)} inputMode="numeric" dir="ltr" disabled={!open} /></Field>
        <Field label={R.result}>
          <select value={result} onChange={(e) => setResult(e.target.value as ResultCode)} disabled={!open}>
            {(Object.keys(RESULT_LABEL) as ResultCode[]).map((c) => <option key={c} value={c}>{RESULT_LABEL[c]}</option>)}
          </select>
        </Field>
        {result === 'no_show' && <Field label={R.noShowReason}><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>}
        {events.length > 1 && (
          <Field label={R.exam}>
            <select value={eventId} onChange={(e) => setEventId(e.target.value)} disabled={!open}>
              <option value="">{R.examAny}</option>
              {events.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
            </select>
          </Field>
        )}
        <button className="btn sm" disabled={!open || !nid.trim() || (result === 'no_show' && !reason.trim())} onClick={add}>{R.add}</button>
      </div>
      {rows.length > 0 && (
        <table className="t">
          <thead><tr><th>#</th><th>{R.nid}</th><th>{R.result}</th>{events.length > 1 && <th>{R.exam}</th>}<th>{R.noShowReason}</th><th /></tr></thead>
          <tbody>
            {rows.map((r, i) => {
              const err = errors.filter((e) => e.row === i + 1)
              return (
                <tr key={i}>
                  <td className="num">{i + 1}</td>
                  <td className="num" dir="ltr">{r.national_id}</td>
                  <td>{RESULT_LABEL[r.result]}</td>
                  {events.length > 1 && <td>{eventTitle(r.event_id)}</td>}
                  <td>{r.reason}{err.map((e) => <div key={e.message} className="faint" style={{ color: 'var(--brick)' }} role="alert">{e.message}</div>)}</td>
                  <td><button className="btn sm ghost" onClick={() => { setRows(rows.filter((_, j) => j !== i)); setErrors([]) }}>{R.remove}</button></td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      {rows.length > 0 && <div><button className="btn sm primary" disabled={!open || busy} onClick={save}>{R.saveAll(rows.length)}</button></div>}
    </div>
  )
}

/** הפקת ערכת PDF כמשימת רקע: בקשה, שאילתה כל כמה שניות עד שמוכנה, והורדה. */
export function KitButton({ sessionId }: { sessionId: number }) {
  const act = useAct()
  const [kit, setKit] = useState<KitStatus | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const poll = async () => {
    const k = await act(() => api<KitStatus>(`/makeup-sessions/${sessionId}/kit`))
    if (k) setKit(k)
    if (k && kitPending(k)) timer.current = window.setTimeout(poll, 2000)
  }
  useEffect(() => { void poll(); return () => window.clearTimeout(timer.current) }, [sessionId]) // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => {
    const k = await act(() => post<KitStatus>(`/makeup-sessions/${sessionId}/kit`, {}))
    if (k) { setKit(k); window.clearTimeout(timer.current); timer.current = window.setTimeout(poll, 1500) }
  }
  const busy = kitPending(kit)
  return (
    <span className="row" style={{ gap: 6 }}>
      <button className="btn" disabled={busy} onClick={start}><Icon name="print" /> {busy ? R.kitBusy : R.kit}</button>
      {kit?.status === 'ok' && kit.file && <button className="btn primary" onClick={() => act(() => downloadFile(kit.file!.id))}>{R.kitDownload}</button>}
      {kit?.status === 'failed' && <span className="tag bad">{kit.error ?? R.kitFailed}</span>}
    </span>
  )
}
