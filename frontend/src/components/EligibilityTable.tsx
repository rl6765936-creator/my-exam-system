// תור בקשות ההשלמה של המרכזת (M3, ומאז M4 #153 עם יום וסיבה): אישור מרוכז של המסומנות, דחייה אחת-אחת עם
// נימוק חובה, "תגשי אליי", וניסיונות קודמים. משמש את /coordinator/eligibility, את "בקשות ממתינות" במסך הבית
// ואת החיפוש לפי ת"ז (/coordinator/makeup-lookup).
import { useState } from 'react'
import { post } from '../api'
import { short } from '../dates'
import { T } from '../texts'
import { ReasonBox, useAct } from '../ui'

export type PreviousAttempt = { attempt: number; status: string; result: string | null; result_label: string }
export type EligibilityRow = {
  id: number
  student: string
  home_class?: string | null
  event: string
  event_date: string
  subject?: string | null
  reason: string
  reason_label: string
  attempt: number
  previous: PreviousAttempt[]
  by_secretary?: boolean
  waiting_school_days?: number
  overdue?: boolean
  slot?: { id: number; date: string; time: string } | null
  request_reason?: string | null
  see_me?: boolean
  super_may_decide?: boolean // תפקיד-על (#201): דחוף או שהמרכזת לא ענתה בזמן
}

const M = T.makeups

/** superMode: בעלת תפקיד-על שמחליטה במקום המרכזת (#201) – רק בשורות super_may_decide, תמיד עם סיבה, בלי אישור מרוכז. */
export function EligibilityTable({ rows, onDone, superMode = false }: { rows: EligibilityRow[]; onDone: () => void; superMode?: boolean }) {
  const act = useAct()
  const [sel, setSel] = useState<number[]>([])
  const [rej, setRej] = useState<number | null>(null)
  const [superFor, setSuperFor] = useState<{ id: number; approve: boolean } | null>(null)
  const [gone, setGone] = useState<number[]>([])
  const [asked, setAsked] = useState<number[]>([])
  const left = rows.filter((r) => !gone.includes(r.id))
  const decide = async (ids: number[], approve: boolean, note?: string) => {
    const ok = await act(() => post('/makeup-requests/eligibility', { ids, approve, note }), approve ? M.approved : M.rejected)
    if (ok) {
      setGone([...gone, ...ids])
      setSel(sel.filter((x) => !ids.includes(x)))
      onDone()
    }
  }
  const seeMe = async (id: number) => {
    if (await act(() => post(`/makeup-requests/${id}/see-me`), M.seeMeSent)) {
      setAsked([...asked, id])
      onDone()
    }
  }
  const toggle = (id: number, on: boolean) => setSel(on ? [...sel, id] : sel.filter((x) => x !== id))
  const allOn = left.length > 0 && left.every((r) => sel.includes(r.id))
  return (
    <div className="stack-sm">
      <table className="t">
        <thead>
          <tr>
            <th>{!superMode && <input type="checkbox" aria-label={M.selectAll} checked={allOn} onChange={(e) => setSel(e.target.checked ? left.map((r) => r.id) : [])} />}</th>
            <th>{M.cols.student}</th><th>{M.cols.exam}</th><th>{M.cols2.day}</th><th>{M.cols2.studentReason}</th><th>{M.cols.reason}</th><th>{M.cols.attempt}</th>
            <th>{M.cols.previous}</th><th>{M.cols.waiting}</th><th />
          </tr>
        </thead>
        <tbody>
          {left.map((r) => (
            <tr key={r.id}>
              <td>{!superMode && <input type="checkbox" aria-label={M.select(r.student)} checked={sel.includes(r.id)} onChange={(e) => toggle(r.id, e.target.checked)} />}</td>
              <td>{r.student}{r.home_class && <div className="faint">{r.home_class}</div>}{r.by_secretary && <div className="faint">{M.bySecretary}</div>}</td>
              <td>{r.event}<div className="faint">{r.subject ? `${r.subject} · ` : ''}{short(r.event_date)}</div></td>
              <td>{r.slot ? <>{short(r.slot.date)} <span className="num">{r.slot.time}</span></> : <span className="faint">{M.noDay}</span>}</td>
              <td>{r.request_reason || <span className="faint">—</span>}{(r.see_me || asked.includes(r.id)) && <div><span className="tag">{M.seeMeTag}</span></div>}</td>
              <td>{r.reason_label}</td>
              <td className="num">{r.attempt}</td>
              <td>{r.previous.length ? r.previous.map((p) => <div key={p.attempt}>{M.attemptOf(p.attempt)}: {p.result_label}</div>) : <span className="faint">{M.noPrevious}</span>}</td>
              <td>
                {r.waiting_school_days !== undefined && <span className="num">{M.waitingDays(r.waiting_school_days)}</span>}
                {r.overdue && <span className="tag mark" style={{ marginRight: 6 }}>{M.reminder}</span>}
              </td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {superMode ? (!r.super_may_decide ? <span className="faint">{M.superWait}</span> : superFor && superFor.id === r.id ? (
                  <ReasonBox label={M.superReason} danger={!superFor.approve} sendText={superFor.approve ? M.approve : M.reject}
                    onCancel={() => setSuperFor(null)} onSend={(t) => { const approve = superFor.approve; setSuperFor(null); decide([r.id], approve, t) }} />
                ) : (
                  <>
                    <button className="btn sm primary" onClick={() => setSuperFor({ id: r.id, approve: true })}>{M.approve}</button>{' '}
                    <button className="btn sm" onClick={() => setSuperFor({ id: r.id, approve: false })}>{M.reject}</button>
                  </>
                )) : rej === r.id ? (
                  <ReasonBox label={M.rejectLabel} danger sendText={M.reject} onCancel={() => setRej(null)}
                    onSend={(t) => { setRej(null); decide([r.id], false, t) }} />
                ) : (
                  <>
                    <button className="btn sm primary" onClick={() => decide([r.id], true)}>{M.approve}</button>{' '}
                    <button className="btn sm" onClick={() => setRej(r.id)}>{M.reject}</button>{' '}
                    {!r.see_me && !asked.includes(r.id) && <button className="btn sm ghost" onClick={() => seeMe(r.id)}>{M.seeMe}</button>}
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {left.length > 0 && !superMode && (
        <div className="row">
          <button className="btn sm mark" disabled={!sel.length} onClick={() => decide(sel, true)}>{M.approveSelected(sel.length)}</button>
        </div>
      )}
    </div>
  )
}
