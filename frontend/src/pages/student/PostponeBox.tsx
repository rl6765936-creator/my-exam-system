import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { post } from '../../api'
import { short } from '../../dates'
import { T } from '../../texts'
import { Modal, useAct } from '../../ui'
import { emptyForm, formPayload, formValid, kindOf, PostponeDetailsView, PostponeFields, type PostponeForm } from './PostponeFields'
import '../../design-postpone.css'

const X = T.postponements

export type PostponeState = {
  show_button: boolean
  can_submit: boolean
  deadline_passed: boolean
  deadline?: string
  /** התלמידה כבר עברה להשלמה של המבחן בלי בקשה משלה (למשל השלמת קודש בשרשרת): "עבר להשלמה" במקום הכפתור */
  moved_to_makeup?: boolean
  /** תווית עילה ← סוג פרטים (family_event / illness), מהשרת: המיפוי נמצא במקום אחד, ב-services/postpone_details */
  detail_kinds?: Record<string, string>
  request: { id: number; status: string; reason: string; reason_text?: string | null; decision_note?: string | null; details?: Record<string, any> | null; note?: string | null } | null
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
  const labelId = useId()
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  const [form, setForm] = useState<PostponeForm>(emptyForm)
  const [msg, setMsg] = useState<string | null>(null)
  // חלונית אישור אחרי שליחה מוצלחת: היום עוד לא נקבע, והאחריות לעקוב אצל התלמידה
  const [sent, setSent] = useState(false)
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
  const isOther = reason === X.other
  // טקסט חופשי נשלח רק כשנבחרה "אחר" (בלבד הוא מספיק, כמו קודם)
  const freeText = isOther ? text.trim() : ''
  const kind = kindOf(reason, state.detail_kinds)
  const valid = ((!!reason && !isOther) || !!freeText) && formValid(kind, form)
  return (
    <div className="pp-box">
      {r && r.status !== 'cancelled' ? (
        <div className={'d-note pp-note ' + tone}>
          <b>{X.status[r.status] ?? r.status}</b> ({X.reasonLabel}: {r.reason}{r.reason_text ? `, ${r.reason_text}` : ''})
          <PostponeDetailsView details={r.details} note={r.note} />
          {r.decision_note && <div>{r.decision_note}</div>}
          {r.status === 'pending' && (
            <div>
              <div>{X.waiting}</div>
              <button className="d-link" onClick={async () => { if (await act(() => post(`/me/postpone/${r.id}/cancel`), X.cancelled)) { setFocusTo('button'); reload() } }}>{X.cancelRequest}</button>
            </div>
          )}
          {r.status === 'approved' && <div><Link className="d-link" to="/me/makeups">{X.toMakeup}</Link></div>}
        </div>
      ) : state.moved_to_makeup ? (
        <div className="d-note pp-note">
          <b>{X.movedToMakeup}</b>
          <div><Link className="d-link" to="/me/makeups">{X.toMakeup}</Link></div>
        </div>
      ) : state.show_button && (
        !asking ? (
          <>
            <button ref={btnRef} className="d-btn d-btn-yellow pp-open" disabled={!state.can_submit} onClick={() => setAsking(true)}>{X.button}</button>
            {state.deadline_passed && state.deadline && <div className="pp-hint">{X.deadline(short(state.deadline))}</div>}
          </>
        ) : (
          <div className="pp-form">
            <div id={labelId} className="pp-label">{X.reasonLabel}</div>
            <div className="pp-chips" role="group" aria-labelledby={labelId}>
              {reasons.map((o, i) => (
                <button key={o} type="button" autoFocus={i === 0} aria-pressed={reason === o}
                  className={'d-chip' + (reason === o ? ' d-chip-on' : '')} onClick={() => setReason(o)}>{o}</button>
              ))}
            </div>
            {isOther && (
              <label className="pp-free">
                <span>{X.freeText}</span>
                <textarea className="d-field" value={text} onChange={(x) => setText(x.target.value)} />
              </label>
            )}
            <PostponeFields kind={kind} form={form} onChange={setForm} />
            <div className="pp-actions">
              <button className="d-btn" disabled={!valid} onClick={async () => {
                const res = await act(() => post('/me/postpone', { event_id: eventId, reason: reason || null, reason_text: freeText || null, ...formPayload(kind, form) }))
                if (res) { setAsking(false); setMsg(res.message); setSent(true); setForm(emptyForm); setReason(''); setText(''); reload() }
              }}>{X.send}</button>
              <button className="d-link" onClick={() => { setAsking(false); setFocusTo('button') }}>{X.cancel}</button>
            </div>
          </div>
        )
      )}
      {sent && (
        <Modal title={X.sentTitle} onClose={() => { setSent(false); setFocusTo('msg') }} className="pp-sent">
          <div className="stack">
            <p>{X.sentBody}</p>
            <button className="d-btn" autoFocus onClick={() => { setSent(false); setFocusTo('msg') }}>{X.sentOk}</button>
          </div>
        </Modal>
      )}
      {/* אזור חי קבוע, כדי שקורא המסך יכריז על ההודעה מהשרת (FIX72) */}
      <div role="status">
        {msg && <div ref={msgRef} tabIndex={-1} className="d-note pp-note">{msg}</div>}
      </div>
    </div>
  )
}
