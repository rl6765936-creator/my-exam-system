import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../../api'
import { short } from '../../dates'
import { T } from '../../texts'
import { Field, useAct } from '../../ui'

const X = T.postponements

export type PostponeState = {
  show_button: boolean
  can_submit: boolean
  deadline_passed: boolean
  deadline?: string
  /** התלמידה כבר עברה להשלמה של המבחן בלי בקשה משלה (למשל השלמת קודש בשרשרת): "עבר להשלמה" במקום הכפתור */
  moved_to_makeup?: boolean
  request: { id: number; status: string; reason: string; reason_text?: string | null; decision_note?: string | null } | null
}

/** בקשת דחייה בחלונית פרטי המבחן (P1): הכפתור, או סטטוס הבקשה במקומו (עם ביטול כשהיא ממתינה). עילה מהרשימה
 *  או טקסט חופשי. אחרי ביטול אפשר להגיש שוב; אחרי דחייה הכפתור לא חוזר (השרת אוכף). */
export function PostponeBox({ eventId, state, reasons, reload }: {
  eventId: number
  state: PostponeState
  reasons: string[]
  reload: () => void
}) {
  const act = useAct()
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  // נגישות (FIX72): הכפתור שנלחץ נעלם כשהטופס מחליף אותו, ולכן מעבירים את הפוקוס ביד – לטופס, להודעה או לכפתור החוזר
  const [focusTo, setFocusTo] = useState<'msg' | 'button' | null>(null)
  const msgRef = useRef<HTMLDivElement>(null)
  const btnRef = useRef<HTMLButtonElement>(null)
  // היעד עוד לא תמיד על המסך (למשל הכפתור חוזר רק אחרי טעינה מחדש של הסטטוס), ולכן מחכים לו עד שהוא מופיע
  useEffect(() => {
    const el = focusTo === 'msg' ? msgRef.current : focusTo === 'button' ? btnRef.current : null
    if (el) { el.focus(); setFocusTo(null) }
  }, [focusTo, msg, asking, state.request?.status])
  const r = state.request
  const tone = r?.status === 'approved' ? 'ok' : r?.status === 'rejected' ? 'bad' : ''
  const valid = (!!reason && reason !== X.other) || !!text.trim()
  return (
    <div style={{ borderTop: '2px solid var(--ink)', paddingTop: 12 }}>
      {r && r.status !== 'cancelled' ? (
        <div className={'note ' + tone}>
          <b>{X.status[r.status] ?? r.status}</b> ({X.reasonLabel}: {r.reason}{r.reason_text ? `, ${r.reason_text}` : ''})
          {r.decision_note && <div>{r.decision_note}</div>}
          {r.status === 'pending' && (
            <div style={{ marginTop: 6 }}>
              <div>{X.waiting}</div>
              <button className="btn sm" style={{ marginTop: 6 }} onClick={async () => { if (await act(() => post(`/me/postpone/${r.id}/cancel`), X.cancelled)) { setFocusTo('button'); reload() } }}>{X.cancelRequest}</button>
            </div>
          )}
          {r.status === 'approved' && <div style={{ marginTop: 6 }}><Link to="/me/makeups">{X.toMakeup}</Link></div>}
        </div>
      ) : state.moved_to_makeup ? (
        <div className="note">
          <b>{X.movedToMakeup}</b>
          <div style={{ marginTop: 6 }}><Link to="/me/makeups">{X.toMakeup}</Link></div>
        </div>
      ) : state.show_button && (
        !asking ? (
          <>
            <button ref={btnRef} className="btn mark" disabled={!state.can_submit} onClick={() => setAsking(true)}>{X.button}</button>
            {state.deadline_passed && state.deadline && <div className="faint">{X.deadline(short(state.deadline))}</div>}
          </>
        ) : (
          <div className="stack-sm">
            <Field label={X.reasonLabel}>
              <select autoFocus value={reason} onChange={(x) => setReason(x.target.value)}>
                <option value="">{X.pick}</option>
                {reasons.map((o) => <option key={o}>{o}</option>)}
              </select>
            </Field>
            <Field label={X.freeText}><textarea value={text} onChange={(x) => setText(x.target.value)} /></Field>
            <div className="row">
              <button className="btn primary" disabled={!valid} onClick={async () => {
                const res = await act(() => post('/me/postpone', { event_id: eventId, reason: reason || null, reason_text: text.trim() || null }))
                if (res) { setAsking(false); setMsg(res.message); setFocusTo('msg'); reload() }
              }}>{X.send}</button>
              <button className="btn ghost" onClick={() => { setAsking(false); setFocusTo('button') }}>{X.cancel}</button>
            </div>
          </div>
        )
      )}
      {/* אזור חי קבוע, כדי שקורא המסך יכריז על ההודעה מהשרת (FIX72) */}
      <div role="status">
        {msg && <div ref={msgRef} tabIndex={-1} className="note" style={{ marginTop: 8 }}>{msg}</div>}
      </div>
    </div>
  )
}
