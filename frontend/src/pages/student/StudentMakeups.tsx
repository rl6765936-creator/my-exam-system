// ההשלמות שלי (M3, ומאז M4 #153): כרטיס לכל חובה פתוחה. "השלמה" = יום וסיבה בשלב אחד.
// עד שהמרכזת מאשרת, היום מוצג באפור. אחרי השיבוץ: צינתוק, החלפת יום וביטול.
import { useEffect, useState } from 'react'
import { post } from '../../api'
import { long, short } from '../../dates'
import { HDate } from '../../components/HDate'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Field, Icon, Loading, Modal, PageHead, ReasonBox, useAct, useToast } from '../../ui'

const M = T.makeups

/** כרטיס חובה מ-GET /me/duties (השדות בשרת: services/makeup_requests.duty_card). */
export type DutyCard = {
  id: number; subject: string; event: string; event_date: string; reason: string; reason_code: string
  status: string | null; status_label: string; next_action: 'request' | 'pending' | 'pick' | 'assigned' | null
  attempts: number; request_opened_at: string | null; request_id: number | null
  needs_approval?: boolean; in_person?: boolean; request_reason?: string | null
  rejection_note?: string | null // רק כשהמרכזת בחרה שהתלמידה תראה את הנימוק (FIX54)
  slot?: { id?: number; date: string; time: string; pending?: boolean }; call_date?: string | null
  can_return_to_original?: boolean
  can_request_change?: boolean; change_request_pending?: boolean; change_to?: { date: string; time: string }
}
type Duties = { cards: DutyCard[]; reasons?: string[]; other_reason?: string }
type SlotOption = { id: number; date: string; time: string; full: boolean; current?: boolean }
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
    <div className="stack">
      <PageHead title={M.mineTitle} sub={M.mineSub} />
      {!data.cards.length ? <Empty>{M.noDuties}</Empty> : (
        <div className="grid2">
          {data.cards.map((c) => (
            <div key={c.id} className="debt-card">
              <div className="body stack-sm">
                <div className="row spread top">
                  <div>
                    <h2 id={`duty-${c.id}`}>{c.subject}</h2>
                    <div className="faint">{c.event} · {M.originalDate} <HDate d={c.event_date} /> · {M.reason}: {c.reason}</div>
                    <div className="faint">
                      {M.attempts}: <span className="num">{c.attempts}</span>
                      {c.request_opened_at && <> · {M.openedAt} <HDate d={c.request_opened_at.slice(0, 10)} /></>}
                    </div>
                  </div>
                  <span className={'stamp'} style={{ color: c.next_action === 'pick' || c.next_action === 'request' ? 'var(--brick)' : c.next_action === 'assigned' ? 'var(--green)' : 'var(--ink-2)' }}>{c.status_label}</span>
                </div>
                {c.slot && (
                  <div data-testid={`slot-${c.id}`} className={c.slot.pending ? 'faint' : undefined} style={{ fontSize: 19 }}>
                    <Icon name="clock" /> <b><HDate d={c.slot.date} long /></b> {M.atTime} <span className="num">{c.slot.time}</span>
                    {c.slot.pending && <span className="tag" style={{ marginRight: 8 }}>{M.pendingNote}</span>}
                  </div>
                )}
                {c.next_action === 'pending' && c.in_person && <div className="note plain">{M.inPersonNote}</div>}
                {c.request_reason && c.next_action === 'pending' && <div className="faint">{M.yourReason}: {c.request_reason}</div>}
                {c.rejection_note && <div className="note plain">{M.rejectionNote}: {c.rejection_note}</div>}
                {c.can_return_to_original && (
                  <div className="note plain stack-sm">
                    <div>{M.returnNote}</div>
                    <button className="btn sm" aria-describedby={`duty-${c.id}`} onClick={async () => { if (await act(() => post(`/me/makeups/${c.id}/return-to-original`), M.returnDone)) reload() }}>{M.returnToOriginal}</button>
                  </div>
                )}
                {c.next_action === 'request' && <button className="btn mark" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'request' })}>{M.requestBtn}</button>}
                {c.next_action === 'pick' && <button className="btn mark" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'pick' })}>{M.pick}</button>}
                {c.next_action === 'pending' && (
                  <div className="row wrap">
                    <button className="btn sm" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'pick' })}>{M.changeDay}</button>
                    <button className="btn sm ghost" aria-describedby={`duty-${c.id}`} onClick={() => withdraw(c)}>{M.withdrawRequest}</button>
                  </div>
                )}
                {c.next_action === 'assigned' && (
                  <div className="row wrap">
                    {c.call_date && <span className="tag">{M.callReminder(long(c.call_date))}</span>}
                    {c.change_request_pending ? (
                      <>
                        <span className="tag mark">{c.change_to ? M.changePending(short(c.change_to.date)) : M.cancelPending}</span>
                        <button className="btn sm ghost" aria-describedby={`duty-${c.id}`} onClick={() => withdraw(c)}>{M.withdrawChange}</button>
                      </>
                    ) : c.can_request_change && (
                      <>
                        <button className="btn sm" aria-describedby={`duty-${c.id}`} onClick={() => setDialog({ card: c, mode: 'pick' })}>{M.changeDay}</button>
                        <button className="btn sm ghost" aria-describedby={`duty-${c.id}`} onClick={() => (c.needs_approval ? setCancelOf(c) : withdraw(c))}>{M.cancelPlaced}</button>
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      {dialog && (
        <DayDialog card={dialog.card} mode={dialog.mode} reasons={data.reasons ?? []} other={data.other_reason ?? M.otherFallback}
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

/** נתיבים של המזכירות בשם תלמידה (FIX7, #207): אותו טופס ואותם כללים, בנתיבים של `/makeup-requests/duties`. */
export const onBehalfApi = (dutyId: number) => ({
  slots: `/makeup-requests/duties/${dutyId}/slots`, request: `/makeup-requests/duties/${dutyId}/request`,
})
type SecretarySlots = { slots: SlotOption[]; reasons: string[]; other_reason: string }

/** בחירת יום (ובבקשה חדשה גם סיבה). יום מלא מוצג ולא ניתן לבחירה.
 * `api` – המזכירות בשם תלמידה: הימים והסיבות מגיעים מהשרת (onBehalfApi), ורק בקשה חדשה. */
export function DayDialog({ card, mode, reasons, other, api, onClose }: {
  card: Pick<DutyCard, 'id' | 'subject' | 'next_action' | 'needs_approval'>; mode: 'request' | 'pick'
  reasons?: string[]; other?: string; api?: { slots: string; request: string }; onClose: () => void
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
  const changing = card.next_action === 'assigned'
  const reasonOk = mode === 'pick' || (reason && reason !== otherReason) || text.trim()
  const send = async () => {
    if (slot == null) return
    if (mode === 'request') {
      const r = await act(() => post<{ status: string }>(api ? api.request : `/me/makeups/${card.id}/request`, { slot_id: slot, reason: reason || null, reason_text: text.trim() || null }))
      if (r) { toast(api ? (r.status === 'placed' ? M.onBehalfPlaced : M.onBehalfPending) : r.status === 'placed' ? M.sentPlaced : M.sentPending); onClose() }
    } else {
      const r = await act(() => post<{ result: string }>(`/me/makeups/${card.id}/pick`, { slot_id: slot }))
      if (r) { toast(r.result === 'change_requested' ? M.changeSent : r.result === 'pending' ? M.sentPending : M.changed); onClose() }
    }
  }
  return (
    <Modal title={mode === 'request' ? M.requestTitle(card.subject) : changing || card.next_action === 'pending' ? M.changeTitle(card.subject) : `${M.pick}: ${card.subject}`} onClose={onClose}>
      {!data ? <Loading error={res.error} /> : !data.length ? <Empty>{M.noDays}</Empty> : (
        <div className="stack-sm">
          <div className="faint">{M.chooseDay}</div>
          {data.map((s) => (
            <button key={s.id} type="button" className={'btn' + (slot === s.id ? ' primary' : '')} disabled={s.full || s.current}
              aria-pressed={slot === s.id} style={{ width: '100%', justifyContent: 'space-between' }} onClick={() => setSlot(s.id)}>
              <span><HDate d={s.date} long /> · <span className="num">{s.time}</span></span>
              {s.current ? <span className="tag">{M.currentDay}</span> : s.full && <span className="tag mark">{M.dayFull}</span>}
            </button>
          ))}
          {mode === 'request' && (
            <>
              <Field label={M.chooseReason}>
                <select value={reason} onChange={(e) => setReason(e.target.value)}>
                  <option value="">{M.reasonPlaceholder}</option>
                  {reasonList.map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
              </Field>
              <Field label={reason === otherReason ? M.otherNeedsText : M.freeText}>
                {/* בלי aria-label: השם מגיע מהתווית הגלויה של Field, ומתעדכן כשהסיבה נעשית חובה (FIX72) */}
                <textarea value={text} onChange={(e) => setText(e.target.value)} aria-required={reason === otherReason || undefined} />
              </Field>
            </>
          )}
          {changing && card.needs_approval && <div className="note plain">{M.changeNeedsApproval}</div>}
          <div className="row">
            <button className="btn primary" disabled={slot == null || !reasonOk} onClick={send}>{M.sendRequest}</button>
            <button className="btn ghost" onClick={onClose}>{M.dialogCancel}</button>
          </div>
        </div>
      )}
    </Modal>
  )
}
