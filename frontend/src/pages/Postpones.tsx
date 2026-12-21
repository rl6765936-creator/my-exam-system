import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorText, post } from '../api'
import { BulkBar, BulkSummary, SelectAllBox, SelectBox, runBulk, useSelection, type BulkSummaryData } from '../components/BulkActions'
import { HDate } from '../components/HDate'
import { Chip, DefList, Dot, PagedItems, StaffEmpty, type Tone } from '../components/StaffUI'
import { greg } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { PostponeDetailsView } from './student/PostponeFields'
import { Loading, ReasonBox, useAct, useOnce, useToast } from '../ui'

const X = T.postponements
const B = T.bulk

type Row = {
  id: number; student: string; event: string; event_id: number; event_date: string; reason: string; reason_text?: string | null
  details?: Record<string, any> | null; note?: string | null; status: string; status_label?: string; decision_note?: string | null
  urgent: boolean; by_secretary: boolean; can_decide?: boolean; secretary_can_approve?: boolean
}

const dotTone = (r: Row): Tone => (r.status === 'pending' ? (r.urgent ? 'red' : 'yellow') : r.status === 'approved' ? 'green' : 'gray')
const statusTone = (r: Row): Tone => (r.status === 'approved' ? 'green' : r.status === 'pending' ? 'yellow' : 'gray')

export default function Postpones() {
  const act = useAct()
  const { data, error, reload } = useApi<Row[]>('/postpone')
  const [filter, setFilter] = useState<'pending' | 'done'>('pending')
  const [selId, setSelId] = useState<number | null>(null)
  const [busy, once] = useOnce()
  // מחזירה הצלחה, כדי שהבקשה תיחשב מטופלת רק אחרי שההחלטה נשמרה (FIX67). נעולה בזמן שליחה
  const decide = async (id: number, approve: boolean, note?: string) => !!(await once(async () => {
    const body: { approve: boolean; note?: string } = { approve }
    if (note) body.note = note
    const ok = !!(await act(() => post(`/postpone/${id}/decide`, body), approve ? X.approved : X.rejected))
    if (ok) reload()
    return ok
  }))
  // U9 (#448): אישור או דחייה של כל הנבחרות. רק בקשות ממתינות נבחרות; כל אחת עוברת את ההחלטה הבודדת בשרת
  const toast = useToast()
  const bulkRows = (data || []).filter((r) => r.status === 'pending' && (r.can_decide !== false || r.secretary_can_approve))
  const pendingIds = bulkRows.map((r) => r.id)
  const bsel = useSelection(pendingIds)
  const canReject = bulkRows.some((r) => bsel.has(r.id) && r.can_decide !== false)
  const [bulkRej, setBulkRej] = useState(false)
  const [summary, setSummary] = useState<{ data: BulkSummaryData; approve: boolean } | null>(null)
  const decideSelected = (approve: boolean, note?: string) => once(async () => {
    try {
      const res = await runBulk('/postpone/bulk-decide', bsel.ids, { approve, note })
      setBulkRej(false)
      setSummary({ data: res, approve })
      bsel.clear()
      reload()
    } catch (e) {
      toast(errorText(e), true)
    }
  })
  if (!data) return <Loading error={error} />

  const pending = data.filter((r) => r.status === 'pending')
  const shown = filter === 'pending' ? pending : data.filter((r) => r.status !== 'pending')
  const sel = shown.find((r) => r.id === selId) ?? shown[0] ?? null
  // הבקשה הבאה: זו שאחרי הנבחרת ברשימת הממתינות, ומהסוף חוזרים להתחלה
  const nextOf = (r: Row) => pending[pending.findIndex((p) => p.id === r.id) + 1] ?? pending.find((p) => p.id !== r.id) ?? null

  if (!data.length) {
    return (
      <div className="st-split">
        <div className="st-list">
          <div className="st-list-head"><h1>{X.inboxTitle}</h1></div>
        </div>
        <div className="st-detail"><StaffEmpty title={X.emptyAllTitle}>{X.emptyAllBody}</StaffEmpty></div>
      </div>
    )
  }

  return (
    <div className="st-split">
      <section className="st-list" aria-label={X.listLabel}>
        <div className="st-list-head">
          <h1>{X.inboxTitle}</h1>
          <p className="st-sub">{X.inboxWaiting(pending.length)}</p>
        </div>
        <div className="st-filters" role="group" aria-label={X.listLabel}>
          <button type="button" className={'st-filter' + (filter === 'pending' ? ' st-filter-on' : '')} aria-pressed={filter === 'pending'} onClick={() => setFilter('pending')}>{X.filterPending} ({pending.length})</button>
          <button type="button" className={'st-filter' + (filter === 'done' ? ' st-filter-on' : '')} aria-pressed={filter === 'done'} onClick={() => setFilter('done')}>{X.filterDone} ({data.length - pending.length})</button>
        </div>
        {filter === 'pending' && pendingIds.length > 0 && <label className="st-item-all"><SelectAllBox sel={bsel} ids={pendingIds} /> {B.selectAll}</label>}
        {!shown.length && <div className="st-list-empty">{filter === 'pending' ? X.emptyPendingTitle : X.emptyDoneTitle}</div>}
        <PagedItems items={shown} resetKey={filter} render={(r) => (
            <li key={r.id} className={pendingIds.includes(r.id) ? 'st-item-sel' : undefined}>
              {pendingIds.includes(r.id) && <SelectBox sel={bsel} id={r.id} name={r.student} />}
              <button type="button" className={'st-item' + (sel?.id === r.id ? ' st-item-on' : '')} aria-current={sel?.id === r.id ? 'true' : undefined} data-testid={`pp-item-${r.id}`} onClick={() => setSelId(r.id)}>
                <span>
                  <span className="st-item-name">{r.student}</span>
                  <span className="st-item-sub">{r.event} · {greg(r.event_date)}</span>
                  <span className="st-item-chips">
                    <Chip>{r.reason}</Chip>
                    {r.urgent && r.status === 'pending' && <Chip tone="red">{X.urgent}</Chip>}
                    {r.status !== 'pending' && <Chip tone={statusTone(r)}>{r.status_label || r.status}</Chip>}
                  </span>
                </span>
                <Dot tone={dotTone(r)} />
              </button>
            </li>
          )} />
        <p className="st-list-foot">{X.staffSub}</p>
      </section>
      <section className="st-detail" aria-live="polite">
        {sel
          ? <Detail key={sel.id} r={sel} busy={busy} next={filter === 'pending' ? nextOf(sel) : null}
              onNext={(id) => setSelId(id)}
              onDecide={async (approve, note) => {
                const next = nextOf(sel)
                const ok = await decide(sel.id, approve, note)
                if (ok && filter === 'pending') setSelId(next?.id ?? null)
                return ok
              }} />
          : <StaffEmpty title={filter === 'pending' ? X.emptyPendingTitle : X.emptyDoneTitle}>{filter === 'pending' ? X.emptyPendingBody : null}</StaffEmpty>}
      </section>
      <BulkBar sel={bsel} matching={pendingIds} busy={busy}>
        {bulkRej ? (
          <ReasonBox label={B.rejectReason} danger sendText={B.rejectSend} onCancel={() => setBulkRej(false)} onSend={(t) => decideSelected(false, t)} />
        ) : (
          <>
            <button className="btn sm primary" onClick={() => decideSelected(true)}>{B.approve}</button>
            {canReject && <button className="btn sm" onClick={() => setBulkRej(true)}>{B.reject}</button>}
          </>
        )}
      </BulkBar>
      {summary && (
        <BulkSummary summary={summary.data} line={summary.approve ? B.approved : B.rejected}
          names={Object.fromEntries((data || []).map((r) => [r.id, r.student]))} onClose={() => setSummary(null)} />
      )}
    </div>
  )
}

function Detail({ r, busy, next, onNext, onDecide }: {
  r: Row; busy: boolean; next: Row | null; onNext: (id: number) => void; onDecide: (approve: boolean, note?: string) => Promise<boolean>
}) {
  const [note, setNote] = useState('')
  const [err, setErr] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { if (err) box.current?.focus() }, [err])
  const pending = r.status === 'pending'
  const canDecide = pending && r.can_decide !== false
  const secApprove = pending && r.can_decide === false && !!r.secretary_can_approve // מזכירה (R2, #241): רק אישור
  const reject = async () => {
    if (!note.trim()) { setErr(true); return }
    setErr(false)
    await onDecide(false, note.trim())
  }
  return (
    <>
      <h2 className="st-detail-title">{r.student}</h2>
      <div className="st-detail-sub">{r.by_secretary ? X.byStaff : r.event}</div>
      <DefList rows={[
        [X.rowExam, <><Link to={`/events/${r.event_id}`}>{r.event}</Link> · <HDate d={r.event_date} long /></>],
        [X.rowReason, <>{r.reason}{r.urgent && pending && <> <Chip tone="red">{X.urgent}</Chip></>}{r.reason_text && <small>{r.reason_text}</small>}</>],
        [X.rowDetails, r.details?.kind ? <PostponeDetailsView details={r.details} /> : null],
        [X.rowStatus, !pending ? <span className="st-status-line"><Chip tone={statusTone(r)}>{r.status_label || r.status}</Chip></span> : null],
        [X.rowDecision, r.decision_note],
      ]} />
      {r.note && <blockquote className="st-quote" data-testid="pp-note">״{r.note}״</blockquote>}
      {canDecide && (
        <>
          <label className="st-label" htmlFor={`pp-note-${r.id}`}>{X.studentNote}</label>
          <textarea id={`pp-note-${r.id}`} ref={box} className="st-textarea" value={note} aria-invalid={err || undefined} aria-describedby={err ? `pp-err-${r.id}` : undefined}
            onChange={(e) => { setNote(e.target.value); if (err) setErr(false) }} />
          {err && <div className="st-error" id={`pp-err-${r.id}`} role="alert">{X.rejectNeedsNote}</div>}
        </>
      )}
      {(canDecide || secApprove || next) && (
        <div className="st-actions">
          {canDecide && <button type="button" className="st-btn st-btn-primary" disabled={busy} onClick={() => onDecide(true, note.trim() || undefined)}>{X.approveRequest}</button>}
          {secApprove && <button type="button" className="st-btn st-btn-primary" disabled={busy} onClick={() => onDecide(true)}>{T.onBehalf.approve}</button>}
          {canDecide && <button type="button" className="st-btn" disabled={busy} onClick={reject}>{X.reject}</button>}
          {next && <button type="button" className="st-btn st-push" onClick={() => onNext(next.id)}>{X.nextRequest}</button>}
        </div>
      )}
    </>
  )
}
