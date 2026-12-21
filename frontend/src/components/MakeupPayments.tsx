// תשלום על השלמה במזכירות (החלטה 1690).
// UnpaidMakeups: "אושרו וטרם שולמו" ב"מה מחכה לי היום" של המזכירה, עם "שולם" (בחלונית אישור) וביטול באותו יום.
// MakeupPaymentStatus: מצב התשלום לקריאה בלבד אצל המרכזת (תגית "ממתינה לתשלום" / "שולם").
import { useState } from 'react'
import { post } from '../api'
import { useApi } from '../hooks'
import { StaffPager, usePaged } from './StaffUI'
import { T } from '../texts'
import { Empty, Loading, Modal, useAct } from '../ui'
import { HDate } from './HDate'

const P = T.makeupPayment

export type PaymentRow = {
  request_id: number; student: string; subject: string; exam: string
  slot_date: string | null; slot_time: string | null; due_date: string | null; days_left: number | null
  status: 'unpaid' | 'paid'; paid_at: string | null; can_undo: boolean
}

export function UnpaidMakeupsView({ rows, onPaid, onUndo }: {
  rows: PaymentRow[]; onPaid: (r: PaymentRow) => void; onUndo: (r: PaymentRow) => void
}) {
  const [confirm, setConfirm] = useState<PaymentRow | null>(null)
  const [undoOf, setUndoOf] = useState<PaymentRow | null>(null)
  const paged = usePaged(rows)
  return (
    <section className="card stack" data-section="unpaid_makeups">
      <div>
        <h2 className="row">{P.title} <span className="tag ink">{rows.length}</span></h2>
        <span className="faint">{P.sub}</span>
      </div>
      {!rows.length ? <Empty>{P.empty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead>
              <tr><th>{P.colStudent}</th><th>{P.colExam}</th><th>{P.colDay}</th><th>{P.colDue}</th><th>{P.colLeft}</th><th /></tr>
            </thead>
            <tbody>
              {paged.pageItems.map((r) => (
                <tr key={r.request_id} data-row={r.request_id}>
                  <td><b>{r.student}</b></td>
                  <td>{r.subject === r.exam ? r.exam : <>{r.subject} <span className="faint">· {r.exam}</span></>}</td>
                  <td>{r.slot_date && <><HDate d={r.slot_date} /> <span className="num">{r.slot_time}</span></>}</td>
                  <td>{r.due_date && <HDate d={r.due_date} />}</td>
                  <td>{r.status === 'unpaid' && r.days_left !== null && <span className={'tag' + (r.days_left <= 1 ? ' mark' : '')}>{P.daysLeft(r.days_left)}</span>}</td>
                  <td>
                    {r.status === 'unpaid'
                      ? <button className="btn primary" onClick={() => setConfirm(r)}>{P.paid}</button>
                      : r.can_undo && <button className="btn" onClick={() => setUndoOf(r)}>{P.undo}</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <StaffPager {...paged.pager} />
        </div>
      )}
      {confirm && (
        <Modal title={P.confirmTitle} onClose={() => setConfirm(null)}>
          <div className="stack">
            <p>{P.confirmBody(confirm.student, confirm.exam)}</p>
            <div className="row">
              <button className="btn primary" onClick={() => { onPaid(confirm); setConfirm(null) }}>{P.confirmYes}</button>
              <button className="btn" onClick={() => setConfirm(null)}>{P.confirmNo}</button>
            </div>
          </div>
        </Modal>
      )}
      {undoOf && (
        <Modal title={P.undoTitle} onClose={() => setUndoOf(null)}>
          <div className="stack">
            <p>{P.undoBody(undoOf.student)}</p>
            <div className="row">
              <button className="btn primary" onClick={() => { onUndo(undoOf); setUndoOf(null) }}>{P.undoYes}</button>
              <button className="btn" onClick={() => setUndoOf(null)}>{P.confirmNo}</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  )
}

/** הרשימה של המזכירה. אחרי "שולם" השורה נשארת עד סוף הביקור עם כפתור "ביטול סימון שולם" (באותו יום, לטעות),
 * ומיד אחרי רענון היא יוצאת מרשימת הממתינות. */
export function UnpaidMakeups() {
  const act = useAct()
  const { data, error, reload } = useApi<{ rows: PaymentRow[] }>('/makeup-payments/unpaid', { every: 120000 })
  const [justPaid, setJustPaid] = useState<PaymentRow[]>([])
  if (!data) return <Loading error={error} />
  const paid = async (r: PaymentRow) => {
    const res = await act(() => post<PaymentRow>(`/makeup-payments/${r.request_id}/paid`), P.marked)
    if (res) {
      setJustPaid([...justPaid.filter((x) => x.request_id !== r.request_id), { ...r, ...res }])
      reload()
    }
  }
  const undo = async (r: PaymentRow) => {
    if (await act(() => post(`/makeup-payments/${r.request_id}/undo`), P.undone)) {
      setJustPaid(justPaid.filter((x) => x.request_id !== r.request_id))
      reload()
    }
  }
  const open = new Set(data.rows.map((r) => r.request_id))
  const rows = [...data.rows, ...justPaid.filter((r) => !open.has(r.request_id))]
  return <UnpaidMakeupsView rows={rows} onPaid={paid} onUndo={undo} />
}

export function MakeupPaymentStatusView({ rows }: { rows: PaymentRow[] }) {
  const paged = usePaged(rows)
  if (!rows.length) return null
  return (
    <section className="card stack" data-section="payment_status">
      <div>
        <h2>{P.statusTitle}</h2>
        <span className="faint">{P.statusSub}</span>
      </div>
      <div className="t-wrap">
        <table className="t">
          <thead><tr><th>{P.colStudent}</th><th>{P.colExam}</th><th>{P.colDay}</th><th>{P.colDue}</th><th /></tr></thead>
          <tbody>
            {paged.pageItems.map((r) => (
              <tr key={r.request_id}>
                <td><b>{r.student}</b></td>
                <td>{r.exam}</td>
                <td>{r.slot_date && <HDate d={r.slot_date} />}</td>
                <td>{r.status === 'unpaid' && r.due_date && <HDate d={r.due_date} />}</td>
                <td><span className={'tag' + (r.status === 'unpaid' ? ' mark' : '')} data-chip={r.status}>{r.status === 'unpaid' ? P.chipPending : P.chipPaid}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
        <StaffPager {...paged.pager} />
      </div>
    </section>
  )
}

export function MakeupPaymentStatus() {
  const { data } = useApi<{ rows: PaymentRow[] }>('/makeup-payments/status')
  return data ? <MakeupPaymentStatusView rows={data.rows} /> : null
}
