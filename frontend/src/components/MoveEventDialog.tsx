// U7 (#446): חלונית האישור הקצרה אחרי גרירת אירוע בלוח (או Enter במקלדת). אין כאן לוגיקה חדשה של שינוי תאריך:
// הסיכום הוא הבדיקה היבשה (change-date/preview), והשליחה היא אותו מסלול של מסך האירוע – change-date
// (כולל בקשת אישור והודעות), שרשרת (chain), ואישור "מקרה חריג" ליום שישי. לכל השאר – מסך שינוי התאריך המלא.
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { post, ApiError } from '../api'
import { short } from '../dates'
import { askExceptionalDay, needsExceptionalConfirm } from '../exceptionalDay'
import { dateChangeNotes, isExternal } from '../publishedChanges'
import { kodeshNote, type ChainOption, type KodeshMakeup } from '../chain'
import { T } from '../texts'
import { Field, Modal, useAct } from '../ui'
import type { MovePreview } from '../boardDrag'
import ChainOptions from './ChainOptions'
import { FindingList } from './ClashPanel'

const M = T.boardDrag

type Props = {
  e: { id: number; title: string; date: string; type: string }
  to: string
  /** תשובת הבדיקה היבשה מהגרירה, אם כבר הגיעה. אחרת נבדק כאן */
  preview?: MovePreview
  onClose: () => void
  onMoved: () => void
}

export default function MoveEventDialog({ e, to, preview, onClose, onMoved }: Props) {
  const act = useAct()
  const [pv, setPv] = useState<MovePreview | null>(preview ?? null)
  const [reason, setReason] = useState('')
  const [urgent, setUrgent] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (preview) return
    post<MovePreview>(`/events/${e.id}/change-date/preview`, { date: to })
      .then(setPv).catch((x: ApiError) => setPv({ rule_error: x.message, findings: [] }))
  }, [e.id, to, preview])

  const send = async (send_request: boolean, confirm_friday = false) => {
    setBusy(true)
    const r = await act(() => post<any>(`/events/${e.id}/change-date`, { date: to, reason, send_request, urgent, confirm_friday }))
    setBusy(false)
    if (needsExceptionalConfirm(r)) {
      if (askExceptionalDay(r.exceptional_day)) await send(send_request, true)
      return
    }
    if (r?.saved) { onMoved(); return }
    if (r) setPv((p) => ({ ...p, ...r })) // התגלתה התנגשות בינתיים: מציגים אותה ושולחים בקשה
  }
  const sendChain = async (c: ChainOption) => {
    setBusy(true)
    const ok = await act(() => post(`/events/${e.id}/chain`, { steps: c.steps, reason, urgent }), T.eventPage.chainSent)
    setBusy(false)
    if (ok) onMoved()
  }

  const ask = !!pv && !pv.rule_error && (pv.has_clash || pv.needs_request) && !isExternal(e)
  return (
    <Modal title={M.confirmTitle(e.title, short(e.date), short(to))} onClose={onClose}>
      <div className="stack" data-testid="move-dialog">
        {!pv ? <div className="empty">{T.eventPage.checking}</div> : pv.rule_error ? (
          <div className="note bad" role="alert">{pv.rule_error}</div>
        ) : (
          <>
            <div className={ask ? 'note' : 'note ok'} data-testid="move-summary">
              {ask ? M.clashSummary(pv.findings?.length || 0, pv.needs_approval_from || []) : M.noClash}
              {typeof pv.students === 'number' && <div>{T.eventPage.moveAffects} <b className="num">{pv.students}</b> {T.eventPage.studentsNotified}</div>}
            </div>
            {pv.exceptional_day && <div className="note">{T.exceptionalDay.note(pv.exceptional_day.message_he)}</div>}
            {dateChangeNotes(e, to, pv as any).map((n, i) => <div key={i} className={n.tone === 'plain' ? 'note plain' : 'note'}>{n.text}</div>)}
            {pv.findings?.length > 0 && <FindingList findings={pv.findings} />}
            {(pv.kodesh_makeups || []).map((k: KodeshMakeup) => <div key={k.event_id} className="note">{kodeshNote(k, short)}</div>)}
            <Field label={T.eventPage.reasonRequired}>
              <textarea autoFocus value={reason} onChange={(x) => setReason(x.target.value)} style={{ minHeight: 60 }} />
            </Field>
            {pv.has_clash && !isExternal(e) && (
              <ChainOptions chains={pv.chains || []} ceiling={pv.chain_ceiling} explanation={pv.chain_explanation}
                canSend={!!reason.trim()} busy={busy} onSend={sendChain} />
            )}
            <div className="row wrap">
              {ask ? (
                <>
                  <button className="btn primary" disabled={busy || !reason.trim()} onClick={() => send(true)}>{T.eventPage.sendRequestTo(pv.needs_approval_from || [])}</button>
                  <label className="check"><input type="checkbox" checked={urgent} onChange={(x) => setUrgent(x.target.checked)} /> {T.eventPage.urgent}</label>
                </>
              ) : (
                <button className="btn primary" disabled={busy || !reason.trim()} onClick={() => send(false)}>{M.confirmMove}</button>
              )}
              <button className="btn ghost" onClick={onClose}>{M.cancel}</button>
            </div>
          </>
        )}
        <Link to={`/events/${e.id}?change=1&date=${to}`}>{M.fullScreen}</Link>
      </div>
    </Modal>
  )
}
