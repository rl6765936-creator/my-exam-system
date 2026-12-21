// ההשלמות שלי (M3, ומאז M4 #153): כרטיס לכל חובה פתוחה. "השלמה" = יום וסיבה בשלב אחד.
// עד שהמרכזת מאשרת, היום מוצג באפור. אחרי השיבוץ: צינתוק, החלפת יום וביטול.
import { useEffect, useState } from 'react'
import { post } from '../../api'
import { long, short } from '../../dates'
import { HDate } from '../../components/HDate'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { DayDialog } from './MakeupDayPicker'
import { PostponeDetailsView } from './PostponeFields'
import { Empty, Loading, Modal, ReasonBox, useAct } from '../../ui'
import '../../design-makeups.css'
import '../../design-student-v5.css'

const M = T.makeups
const P = T.makeupPayment

/** כרטיס חובה מ-GET /me/duties (השדות בשרת: services/makeup_requests.duty_card). */
export type DutyCard = {
  id: number; subject: string; event: string; event_date: string; reason: string; reason_code: string
  status: string | null; status_label: string; next_action: 'request' | 'pending' | 'pick' | 'unpaid' | 'assigned' | null
  attempts: number; request_opened_at: string | null; request_id: number | null
  needs_approval?: boolean; in_person?: boolean; request_reason?: string | null; request_details?: Record<string, any> | null; request_note?: string | null
  rejection_note?: string | null // רק כשהמרכזת בחרה שהתלמידה תראה את הנימוק (FIX54)
  slot?: { id?: number; date: string; time: string; pending?: boolean; unpaid?: boolean }
  payment?: { due_date: string; days_left: number } // רק כשההשלמה אושרה וממתינה לתשלום (החלטה 1690)
  call_date?: string | null
  can_return_to_original?: boolean
  can_request_change?: boolean; change_request_pending?: boolean; change_to?: { date: string; time: string }
}
type Duties = { cards: DutyCard[]; reasons?: string[]; other_reason?: string; detail_kinds?: Record<string, string> }
type Dialog = { card: DutyCard; mode: 'request' | 'pick' } | null

/** הקישור מההתראה על תוצאה (`?renew=<מזהה חובה>`, M5 #158): פותח ישר את הבקשה לאותה חובה ("הגישי בקשה חדשה"),
 * או את בחירת היום כשהזכאות בתוקף ("לא הגיעה"). חובה שכבר יש לה בקשה פעילה: לא פותח כלום. מיוצא לבדיקה. */
export function renewDialog(cards: DutyCard[], search: string): Dialog {
  const id = Number(new URLSearchParams(search).get('renew'))
  const card = cards.find((c) => c.id === id)
  if (!card || (card.next_action !== 'request' && card.next_action !== 'pick')) return null
  return { card, mode: card.next_action }
}

export default function StudentMakeups() {
  const act = useAct()
  const { data, error, reload } = useApi<Duties>('/me/duties')
  const [dialog, setDialog] = useState<Dialog>(null)
  const [cancelOf, setCancelOf] = useState<DutyCard | null>(null)
  const [renewed, setRenewed] = useState(false)
  useEffect(() => {
    if (!data || renewed) return
    setRenewed(true)
    const d = renewDialog(data.cards, window.location.search)
    if (d) setDialog(d)
  }, [data, renewed])
  if (!data) return <Loading error={error} />
  const withdraw = async (c: DutyCard, reason?: string) => {
    const r = await act(() => post<{ result: string }>(`/me/makeups/${c.id}/withdraw`, { reason }))
    if (r) {
      setCancelOf(null)
      reload()
    }
    return r
  }
  return (
    <div className="sv-page">
      <div className="mk-head">
        <h1 className="sv-h1">{M.mineTitle}</h1>
        <p className="sv-sub">{M.mineSub}</p>
      </div>
      {!data.cards.length ? <Empty>{M.noDuties}</Empty> : (
        <div className="sv-sheet mk-grid">
          {data.cards.map((c) => (
            <div key={c.id} className="mk-card">
              <div className="mk-top">
                <div>
                  <h2 id={`duty-${c.id}`} className="sv-title">{c.subject}</h2>
                  <div className="mk-meta">{c.event} · {M.originalDate} <HDate d={c.event_date} /> · {M.reason}: {c.reason}</div>
                  <div className="mk-meta-2">
                    {M.attempts}: <span className="num">{c.attempts}</span>
                    {c.request_opened_at && <> · {M.openedAt} <HDate d={c.request_opened_at.slice(0, 10)} /></>}
                  </div>
                </div>
                <span className={'sv-chip ' + (c.next_action === 'pick' || c.next_action === 'request' ? 'sv-act' : c.next_action === 'pending' || c.next_action === 'unpaid' ? 'sv-wait' : c.next_action === 'assigned' ? 'sv-ok' : '')}>{c.status_label}</span>
              </div>
              {c.slot && (
                <div data-testid={`slot-${c.id}`} className={'mk-slot' + (c.slot.pending ? ' mk-slot-pending faint' : '')}>
                  <b><HDate d={c.slot.date} long /></b> {M.atTime} <span className="num">{c.slot.time}</span>
                  {c.slot.pending && <span className="d-tag">{M.pendingNote}</span>}
                </div>
              )}
              {c.next_action === 'unpaid' && c.payment && (
                <div className="mk-unpaid" role="note" data-testid={`unpaid-${c.id}`}>
                  <b className="mk-unpaid-lead">{P.noticeLead}</b> {P.noticeBody}{' '}
                  {P.payBy} <b className="d-mark"><HDate d={c.payment.due_date} long /></b>
                  <span className="mk-unpaid-left">{P.daysLeft(c.payment.days_left)}</span>
                </div>
              )}
              {c.next_action === 'pending' && c.in_person && <div className="d-note mk-note">{M.inPersonNote}</div>}
              {c.request_reason && c.next_action === 'pending' && <div className="mk-line">{M.yourReason}: {c.request_reason}<PostponeDetailsView details={c.request_details} note={c.request_note} /></div>}
              {c.rejection_note && <div className="d-note mk-note">{M.rejectionNote}: {c.rejection_note}</div>}
              {c.can_return_to_original && (
                <div className="d-note mk-note stack-sm">
                  <div>{M.returnNote}</div>
                  <button className="d-btn" aria-describedby={`duty-${c.id}`} onClick={async () => { if (await act(() => post(`/me/makeups/${c.id}/return-to-original`), M.returnDone)) reload() }}>{M.returnToOriginal}</button>
                </div>
              )}
              {c.next_action === 'request' && <button className="d-btn d-btn-yellow" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'request' })}>{M.requestBtn}</button>}
              {c.next_action === 'pick' && <button className="d-btn d-btn-yellow" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'pick' })}>{M.pick}</button>}
              {c.next_action === 'pending' && (
                <div className="mk-actions">
                  <button className="d-btn d-btn-ghost" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'pick' })}>{M.changeDay}</button>
                  <button className="d-link" aria-describedby={`duty-${c.id}`} onClick={() => withdraw(c)}>{M.withdrawRequest}</button>
                </div>
              )}
              {c.next_action === 'unpaid' && (
                <div className="mk-actions">
                  <button className="d-link" aria-describedby={`duty-${c.id}`} onClick={() => withdraw(c)}>{P.cancelUnpaid}</button>
                </div>
              )}
              {c.next_action === 'assigned' && (
                <div className="mk-actions">
                  {c.call_date && <span className="d-tag d-tag-white" style={{ background: 'var(--d-hover-2)', color: 'var(--d-text-2)' }}>{M.callReminder(long(c.call_date))}</span>}
                  {c.change_request_pending ? (
                    <>
                      <span className="d-tag d-tag-yellow">{c.change_to ? M.changePending(short(c.change_to.date)) : M.cancelPending}</span>
                      <button className="d-link" aria-describedby={`duty-${c.id}`} onClick={() => withdraw(c)}>{M.withdrawChange}</button>
                    </>
                  ) : c.can_request_change && (
                    <>
                      <button className="d-btn d-btn-ghost" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'pick' })}>{M.changeDay}</button>
                      <button className="d-link" aria-describedby={`duty-${c.id}`} onClick={() => (c.needs_approval ? setCancelOf(c) : withdraw(c))}>{M.cancelPlaced}</button>
                    </>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {dialog && (
        <DayDialog card={dialog.card} mode={dialog.mode} reasons={data.reasons ?? []} other={data.other_reason ?? M.otherFallback} detailKinds={data.detail_kinds}
          onClose={() => { setDialog(null); reload() }} />
      )}
      {cancelOf && (
        <Modal title={M.cancelTitle} onClose={() => setCancelOf(null)}>
          <ReasonBox label={M.cancelReason} sendText={M.cancelSend} onCancel={() => setCancelOf(null)}
            onSend={async (t) => { await withdraw(cancelOf, t) }} />
        </Modal>
      )}
    </div>
  )
}

// בחירת היום (DayDialog) עברה לקובץ משלה (UI6); נשאר כאן כייצוא חוזר בשביל מי שמייבא מכאן
export { DayDialog, onBehalfApi } from './MakeupDayPicker'
