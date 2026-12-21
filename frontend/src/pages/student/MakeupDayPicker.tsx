// בחירת יום השלמה (מסך 6 בעיצוב החדש של אזור התלמידה): חלונית עם הימים, הסיבה ושליחה.
// הלוגיקה והקריאות לשרת כמו שהיו ב-StudentMakeups (M4); כאן רק המראה (design-makeup-picker.css).
import { useState } from 'react'
import { post } from '../../api'
import { dayName, gregFull, hebDate } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Field, Loading, Modal, useAct, useToast } from '../../ui'
import { emptyForm, formPayload, formValid, kindOf, PostponeFields } from './PostponeFields'
import { RequestSentModal } from './RequestSentModal'
import type { DutyCard } from './StudentMakeups'
import '../../design-makeup-picker.css'

const M = T.makeups

type SlotOption = { id: number; date: string; time: string; full: boolean; current?: boolean }

/** נתיבים של המזכירות בשם תלמידה (FIX7, #207): אותו טופס ואותם כללים, בנתיבים של `/makeup-requests/duties`. */
export const onBehalfApi = (dutyId: number) => ({
  slots: `/makeup-requests/duties/${dutyId}/slots`, request: `/makeup-requests/duties/${dutyId}/request`,
})
type SecretarySlots = { slots: SlotOption[]; reasons: string[]; other_reason: string; detail_kinds?: Record<string, string> }

/** בחירת יום (ובבקשה חדשה גם סיבה). יום מלא מוצג ולא ניתן לבחירה.
 * `api` – המזכירות בשם תלמידה: הימים והסיבות מגיעים מהשרת (onBehalfApi), ורק בקשה חדשה. */
export function DayDialog({ card, mode, reasons, other, detailKinds, api, onClose }: {
  card: Pick<DutyCard, 'id' | 'subject' | 'next_action' | 'needs_approval'>; mode: 'request' | 'pick'
  reasons?: string[]; other?: string; detailKinds?: Record<string, string>; api?: { slots: string; request: string }; onClose: () => void
}) {
  const act = useAct()
  const toast = useToast()
  const res = useApi<SlotOption[] | SecretarySlots>(api ? api.slots : `/me/makeups/${card.id}/slots`)
  const data = !res.data ? undefined : Array.isArray(res.data) ? res.data : res.data.slots
  const srv = res.data && !Array.isArray(res.data) ? res.data : null
  const reasonList = srv ? srv.reasons : reasons ?? []
  const otherReason = srv ? srv.other_reason : other ?? M.otherFallback
  const [slot, setSlot] = useState<number | null>(null)
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  // פרטים לפי עילה והערה: אותם שדות ואותו אימות כמו בבקשת דחייה (PostponeFields); סוג הפרטים מהשרת
  const [form, setForm] = useState(emptyForm)
  const [sent, setSent] = useState(false)
  const kind = kindOf(reason, srv ? srv.detail_kinds : detailKinds)
  const changing = card.next_action === 'assigned'
  const reasonOk = mode === 'pick' || (((reason && reason !== otherReason) || text.trim()) && formValid(kind, form))
  const send = async () => {
    if (slot == null) return
    if (mode === 'request') {
      const r = await act(() => post<{ status: string }>(api ? api.request : `/me/makeups/${card.id}/request`, { slot_id: slot, reason: reason || null, reason_text: text.trim() || null, ...formPayload(kind, form) }))
      if (!r) return
      // התלמידה שהבקשה שלה ממתינה לאישור: חלונית "הבקשה נשלחה" (היום עוד לא נקבע). שיבוץ מיידי והמזכירה: הודעה קצרה
      if (!api && r.status !== 'placed') { setSent(true); return }
      toast(api ? (r.status === 'placed' ? M.onBehalfPlaced : M.onBehalfPending) : M.sentPlaced)
      onClose()
    } else {
      const r = await act(() => post<{ result: string }>(`/me/makeups/${card.id}/pick`, { slot_id: slot }))
      if (r) { toast(r.result === 'change_requested' ? M.changeSent : r.result === 'pending' ? M.sentPending : M.changed); onClose() }
    }
  }
  if (sent) return <RequestSentModal title={M.sentTitle} body={M.sentBody} ok={M.sentOk} onClose={onClose} />
  return (
    <Modal className="d-mk-modal" title={mode === 'request' ? M.requestTitle(card.subject) : changing || card.next_action === 'pending' ? M.changeTitle(card.subject) : `${M.pick}: ${card.subject}`} onClose={onClose}>
      {!data ? <Loading error={res.error} /> : !data.length ? <Empty>{M.noDays}</Empty> : (
        <div className="d-mk-body">
          <div className="d-mk-label">{M.chooseDay}</div>
          <div className="d-mk-slots">
            {data.map((s) => (
              <button key={s.id} type="button" className={'d-chip d-mk-slot' + (slot === s.id ? ' d-chip-on' : '')} disabled={s.full || s.current}
                aria-pressed={slot === s.id} onClick={() => setSlot(s.id)}>
                <span>יום {dayName(s.date)}, {hebDate(s.date)}<span className="d-mk-sr"> ({gregFull(s.date)})</span> · {s.time}</span>
                {s.current ? <span className="d-mk-tag d-mk-tag-now">{M.currentDay}</span> : s.full && <span className="d-mk-tag">{M.dayFull}</span>}
              </button>
            ))}
          </div>
          {mode === 'request' && (
            <>
              <Field label={M.chooseReason} as="group" className="d-mk-reason">
                <div className="d-mk-chips">
                  {reasonList.map((r) => (
                    <button key={r} type="button" className={'d-chip' + (reason === r ? ' d-chip-on' : '')} aria-pressed={reason === r}
                      onClick={() => setReason(reason === r ? '' : r)}>{r}</button>
                  ))}
                </div>
              </Field>
              {reason === otherReason && (
                <Field label={M.otherNeedsText}>
                  <textarea className="d-field" value={text} onChange={(e) => setText(e.target.value)} aria-required />
                </Field>
              )}
              {(reason || text.trim()) && <div className="d-mk-more"><PostponeFields kind={kind} form={form} onChange={setForm} /></div>}
            </>
          )}
          {changing && card.needs_approval && <div className="d-note">{M.changeNeedsApproval}</div>}
          <div className="d-mk-actions">
            <button className="d-btn" disabled={slot == null || !reasonOk} onClick={send}>{M.sendRequest}</button>
            <button className="d-link" onClick={onClose}>{M.dialogCancel}</button>
          </div>
        </div>
      )}
    </Modal>
  )
}
