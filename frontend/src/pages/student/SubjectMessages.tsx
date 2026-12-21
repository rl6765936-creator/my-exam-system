import { useEffect, useRef, useState } from 'react'
import { errorText, post } from '../../api'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Modal } from '../../ui'
import '../../design-messages.css'

const M = T.subjectMessages
const OPEN_GUARD_MS = 400

export type SubjectMessage = { coordinator_id: number; coordinator: string; subjects: string[]; message: string; seen: boolean }

/** כפתור "הודעות מהמרכזות" עם מונה אדום של הודעות שלא נקראו, וחלונית עם "ראיתי" לכל הודעה (V5).
 *  הודעה שסומנה עוברת ל"נקראו" ויוצאת מהמונה. מרכזת ששינתה נוסח – השרת מחזיר אותה שוב כלא נקראה. */
export function SubjectMessagesButton() {
  const { data, reload } = useApi<SubjectMessage[]>('/me/subject-messages')
  const [open, setOpen] = useState(false)
  if (!Array.isArray(data) || data.length === 0) return null
  const unseen = data.filter((m) => !m.seen).length
  return (
    <>
      <button type="button" className="d-msgbtn" aria-haspopup="dialog" aria-label={M.buttonLabel(unseen)} onClick={() => setOpen(true)}>
        <span className="mk" aria-hidden="true">{M.title}</span>
        {unseen > 0 && <span className="cnt" aria-hidden="true">{unseen}</span>}
      </button>
      {open && <MessagesPopup items={data} onClose={() => { setOpen(false); void reload() }} onChanged={reload} />}
    </>
  )
}

function MessagesPopup({ items, onClose, onChanged }: { items: SubjectMessage[]; onClose: () => void; onChanged: () => Promise<void> }) {
  const [err, setErr] = useState<string | null>(null)
  const [local, setLocal] = useState<Set<number>>(new Set())
  const [focusId, setFocusId] = useState<number | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const openedAt = useRef(Date.now())
  const isSeen = (m: SubjectMessage) => m.seen || local.has(m.coordinator_id)
  // ההודעה עוברת לרשימה אחרת והתיבה נבנית מחדש: מחזירים אליה את הפוקוס
  useEffect(() => {
    if (focusId == null) return
    box.current?.querySelector<HTMLElement>(`[data-cid="${focusId}"]`)?.focus()
    setFocusId(null)
  }, [focusId, local])
  const mark = async (m: SubjectMessage) => {
    // הקשה כפולה על הכפתור לא אמורה לסמן הודעה שנחתה מתחת לעכבר: "ראיתי" רק בבחירה מכוונת
    if (Date.now() - openedAt.current < OPEN_GUARD_MS) return
    setErr(null)
    try {
      await post(`/me/subject-messages/${m.coordinator_id}/seen`)
      setLocal((s) => new Set(s).add(m.coordinator_id))
      setFocusId(m.coordinator_id)
      void onChanged()
    } catch (e) {
      setErr(errorText(e) || M.failed)
    }
  }
  const unseen = items.filter((m) => !isSeen(m))
  const read = items.filter(isSeen)
  const row = (m: SubjectMessage, done: boolean) => (
    <li key={m.coordinator_id} className={'m' + (done ? ' seen' : '')}>
      <div className="tx">
        <div className="who"><b>{m.coordinator}</b> · {m.subjects.join(', ')}</div>
        <div className="body">{m.message}</div>
      </div>
      <label className="chk">
        <input type="checkbox" data-cid={m.coordinator_id} checked={done} disabled={done} aria-label={M.markLabel(m.coordinator)}
          onChange={() => void mark(m)} />
        <span aria-hidden="true">{M.seenLabel}</span>
      </label>
    </li>
  )
  return (
    <Modal title={M.title} onClose={onClose} className="d-msgpop">
      <div ref={box}>
        <p className="hint">{M.hint}</p>
        {unseen.length > 0 && <ul aria-label={M.unseenList}>{unseen.map((m) => row(m, false))}</ul>}
        {read.length > 0 && (
          <>
            <h3 className="sec">{M.readSection}</h3>
            <ul aria-label={M.readSection}>{read.map((m) => row(m, true))}</ul>
          </>
        )}
        {err && <div className="err" role="alert">{err}</div>}
        <div className="foot2"><button type="button" className="d-btn" onClick={onClose}>{M.close}</button></div>
      </div>
    </Modal>
  )
}
