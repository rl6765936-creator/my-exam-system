// תור בקשות ההשלמה של המרכזת (M3, ומאז M4 #153 עם יום וסיבה): אישור מרוכז של המסומנות, דחייה אחת-אחת עם
// נימוק חובה, "תגשי אליי", וניסיונות קודמים. משמש את /coordinator/eligibility, את "בקשות ממתינות" במסך הבית
// ואת החיפוש לפי ת"ז (/coordinator/makeup-lookup).
// U9 (#448): הבחירה ופס הפעולות מהרכיב המשותף (BulkActions): אישור או דחייה של כל הנבחרות (נימוק אחד לכולן),
// כל בקשה לחוד בשרת (partial), וסיכום עם הסיבה לכל אחת שלא בוצעה.
import { useState } from 'react'
import { errorText, post } from '../api'
import { BulkBar, BulkSummary, SelectAllBox, SelectBox, runBulk, useSelection, type BulkSummaryData } from './BulkActions'
import { HDate } from './HDate'
import { PostponeDetailsView } from '../pages/student/PostponeFields'
import { T } from '../texts'
import { ReasonBox, useAct, useOnce, useToast } from '../ui'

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
  details?: Record<string, any> | null
  note?: string | null
  see_me?: boolean
}

const M = T.makeups
const B = T.bulk

export function EligibilityTable({ rows, onDone }: { rows: EligibilityRow[]; onDone: () => void }) {
  const act = useAct()
  const toast = useToast()
  const [rej, setRej] = useState<number | null>(null)
  const [gone, setGone] = useState<number[]>([])
  const [asked, setAsked] = useState<number[]>([])
  const [bulkRej, setBulkRej] = useState(false)
  const [summary, setSummary] = useState<{ data: BulkSummaryData; approve: boolean } | null>(null)
  const [busy, once] = useOnce()
  const left = rows.filter((r) => !gone.includes(r.id))
  const leftIds = left.map((r) => r.id)
  const sel = useSelection(leftIds)
  const decide = async (ids: number[], approve: boolean, note?: string, showNote = false) => {
    // בדחייה: האם התלמידה תראה את הנימוק (ברירת מחדל: לא; FIX54)
    const body = approve ? { ids, approve, note } : { ids, approve, note, show_note_to_student: showNote }
    const ok = await act(() => post('/makeup-requests/eligibility', body), approve ? M.approved : M.rejected)
    if (ok) {
      setGone([...gone, ...ids])
      onDone()
    }
  }
  // פעולה על כל הנבחרות: כל בקשה לחוד (partial), ומה שבוצע יוצא מהרשימה
  const decideSelected = (approve: boolean, note?: string, showNote = false) => once(async () => {
    const body = approve ? { approve, partial: true } : { approve, note, show_note_to_student: showNote, partial: true }
    try {
      const data = await runBulk('/makeup-requests/eligibility', sel.ids, body)
      const done = data.results.filter((r) => r.ok).map((r) => r.id)
      setGone((g) => [...g, ...done])
      setBulkRej(false)
      setSummary({ data, approve })
      onDone()
    } catch (e) {
      toast(errorText(e), true)
    }
  })
  const seeMe = async (id: number) => {
    if (await act(() => post(`/makeup-requests/${id}/see-me`), M.seeMeSent)) {
      setAsked([...asked, id])
      onDone()
    }
  }
  return (
    <div className="stack-sm">
      <table className="t st-elig">
        <thead>
          <tr>
            <th><SelectAllBox sel={sel} ids={leftIds} label={M.selectAll} /></th>
            <th>{M.cols.student}</th><th>{M.cols.exam}</th><th>{M.cols2.day}</th><th>{M.cols2.studentReason}</th><th>{M.cols.reason}</th><th>{M.cols.attempt}</th>
            <th>{M.cols.previous}</th><th>{M.cols.waiting}</th><th />
          </tr>
        </thead>
        <tbody>
          {left.map((r) => (
            <tr key={r.id}>
              <td><SelectBox sel={sel} id={r.id} name={r.student} label={M.select(r.student)} /></td>
              <td>{r.student}{r.home_class && <div className="faint">{r.home_class}</div>}{r.by_secretary && <div className="faint">{M.bySecretary}</div>}</td>
              <td>{r.event}<div className="faint">{r.subject ? `${r.subject} · ` : ''}<HDate d={r.event_date} /></div></td>
              <td>{r.slot ? <><HDate d={r.slot.date} /> <span className="num">{r.slot.time}</span></> : <span className="faint">{M.noDay}</span>}</td>
              <td>{r.request_reason || <span className="faint">—</span>}<PostponeDetailsView details={r.details} note={r.note} />{(r.see_me || asked.includes(r.id)) && <div><span className="tag">{M.seeMeTag}</span></div>}</td>
              <td>{r.reason_label}</td>
              <td className="num">{r.attempt}</td>
              <td>{r.previous.length ? r.previous.map((p) => <div key={p.attempt}>{M.attemptOf(p.attempt)}: {p.result_label}</div>) : <span className="faint">{M.noPrevious}</span>}</td>
              <td>
                {r.waiting_school_days !== undefined && <span className="num">{M.waitingDays(r.waiting_school_days)}</span>}
                {r.overdue && <span className="tag mark" style={{ marginRight: 6 }}>{M.reminder}</span>}
              </td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {rej === r.id ? (
                  <ReasonBox label={M.rejectLabel} danger sendText={M.reject} onCancel={() => setRej(null)}
                    checkLabel={M.showNoteToStudent} onSend={(t, show) => { setRej(null); decide([r.id], false, t, show) }} />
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
      <BulkBar sel={sel} matching={leftIds} busy={busy}>
        {bulkRej ? (
          <ReasonBox label={B.rejectReason} danger sendText={B.rejectSend} onCancel={() => setBulkRej(false)}
            checkLabel={M.showNoteToStudent} onSend={(t, show) => decideSelected(false, t, show)} />
        ) : (
          <>
            <button className="btn sm mark" onClick={() => decideSelected(true)}>{M.approveSelected(sel.count)}</button>
            <button className="btn sm" onClick={() => setBulkRej(true)}>{B.reject}</button>
          </>
        )}
      </BulkBar>
      {summary && (
        <BulkSummary summary={summary.data} line={summary.approve ? B.approved : B.rejected}
          names={Object.fromEntries(rows.map((r) => [r.id, r.student]))} onClose={() => setSummary(null)} />
      )}
    </div>
  )
}
