import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Field, Loading, Modal, ReasonBox, Seg, useAct, useOnce } from '../ui'
import { Chip, StaffEmpty, StaffHead, StatTiles, type Tone } from '../components/StaffUI'
import '../design-staff-students.css'
import { maskNationalId } from '../nationalId'
import { DayDialog, onBehalfApi } from './student/StudentMakeups'
import { T } from '../texts'

export default function Debts({ mine }: { mine?: boolean }) {
  const { has, me } = useAuth()
  const act = useAct()
  const [status, setStatus] = useState('open')
  const [subject, setSubject] = useState('')
  const [q, setQ] = useState('')
  const base = useApi<any>('/basedata')
  const { data, error, reload } = useApi<any[]>(`/debts?status=${status}${subject ? `&subject_id=${subject}` : ''}`)
  const [closing, setClosing] = useState<any>(null)
  const [noteFor, setNoteFor] = useState<any>(null)
  const [assign, setAssign] = useState<any>(null)
  const [onBehalf, setOnBehalf] = useState<any>(null)  // FIX7: בשם התלמידה – יום וסיבה, כמו אצל התלמידה
  const subjects = (base.data?.subjects || []).filter((s: any) => !mine || me?.subjects.some((m) => m.id === s.id))
  const rows = (data || []).filter((d) => !q || d.student.includes(q) || d.national_id.includes(q))

  const X = T.staffStudents
  const noReq = rows.filter((d) => !d.active_request).length
  const inProg = rows.length - noReq
  const pct = (n: number) => (rows.length ? Math.round((n / rows.length) * 100) : 0)
  const stateTone = (d: any) => (d.status.startsWith('closed') ? 'green' : d.status === 'cancelled' ? 'gray' : 'yellow') as Tone

  return (
    <div>
      <StaffHead title={mine ? T.debts.titleMine : has('super_role') && !has('secretary') ? T.debts.titleSuper : T.debts.titleAll} sub={T.debts.sub} />
      {data && (
        <StatTiles tiles={[
          { key: 'debts-total', value: rows.length, label: X.tileOpen, pct: 100, color: 'var(--d-blue)' },
          { key: 'debts-norequest', value: noReq, label: X.tileNoRequest, pct: pct(noReq), color: 'var(--d-yellow)' },
          { key: 'debts-inprogress', value: inProg, label: X.tileInProgress, pct: pct(inProg), color: 'var(--st-dot-green)' },
          { key: 'debts-grads', value: rows.filter((d) => d.student_status === 'graduate').length, label: X.tileGraduates, pct: pct(rows.filter((d) => d.student_status === 'graduate').length), color: 'var(--d-muted-2)' },
        ]} />
      )}
      <div className="sx-bar">
        <div className="st-filters sx-filters" role="group" aria-label={X.statusFilter}>
          {([['open', T.debts.open], ['all', T.debts.all]] as [string, string][]).map(([v, l]) => (
            <button key={v} type="button" className={'st-filter' + (status === v ? ' st-filter-on' : '')} aria-pressed={status === v} onClick={() => setStatus(v)}>{l}</button>
          ))}
        </div>
        <select className="st-input" aria-label={T.reports.colSubject} value={subject} onChange={(e) => setSubject(e.target.value)}>
          <option value="">{T.debts.allSubjects}</option>
          {subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <input type="search" className="st-input" aria-label={T.debts.search} placeholder={T.debts.search} value={q} onChange={(e) => setQ(e.target.value)} />
        <span className="sx-count">{T.debts.count(rows.length)}</span>
      </div>
      {!data ? <Loading error={error} /> : !rows.length ? <StaffEmpty title={T.debts.empty} /> : (
        <div className="sx-table-wrap">
          <table className="st-table">
            <thead><tr><th>{T.debts.colStudent}</th><th>{T.debts.colClass}</th><th>{T.debts.colExam}</th><th>{T.debts.colReason}</th><th>{T.debts.colState}</th><th>{T.debts.colRequest}</th><th /></tr></thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id} className={d.active_request?.status === 'awaiting_session_choice' ? 'st-hot' : undefined}>
                  <td><b className="sx-nowrap">{d.student}</b>{d.student_status === 'graduate' && <> <Chip tone="yellow">{T.debts.graduate}</Chip></>}<span className="sx-sub"><span className="sx-id">{maskNationalId(d.national_id)}</span></span></td>
                  <td>{d.home_class}</td>
                  <td>{d.event}<span className="sx-sub">{d.subject} · <HDate d={d.event_date} /></span></td>
                  <td>{d.reason_label}</td>
                  <td><Chip tone={stateTone(d)}>{d.status_label}</Chip>{d.close_reason && <span className="sx-sub">{d.close_reason}</span>}</td>
                  <td>
                    {d.active_request ? <>{d.active_request.status_label}{d.active_request.slot && <span className="sx-sub">{T.debts.slot} <HDate d={d.active_request.slot.date} /> {d.active_request.slot.time}</span>}<span className="sx-sub">{T.debts.attempt} {d.active_request.attempt}</span></> : <span className="sx-sub">{T.debts.noRequest}</span>}
                  </td>
                  <td className="st-cell-actions">
                    {has('secretary') && !d.active_request && ['open', 'in_progress'].includes(d.status) && (
                      <button type="button" className="st-btn st-btn-sm" onClick={() => setOnBehalf(d)}>{T.debts.openOnBehalf}</button>
                    )}
                    {has('secretary') && d.student_status === 'graduate' && d.active_request?.status === 'awaiting_session_choice' && (
                      <button type="button" className="st-btn st-btn-sm st-btn-yellow" onClick={() => setAssign(d)}>{T.debts.assignGraduate}</button>
                    )}
                    {/* לפי השרת (can_close, FIX67): גם מבחן בלי מקצוע, לפי בעלת האירוע ומי שמחליפה אותה */}
                    {d.can_close && ['open', 'in_progress'].includes(d.status) && (
                      <button type="button" className="st-link" onClick={() => setClosing(d)}>{T.debts.manualClose}</button>
                    )}
                    {has('super_role') && <button type="button" className="st-link st-link-muted" onClick={() => setNoteFor(d)}>{T.debts.note}</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {onBehalf && (
        <DayDialog card={{ id: onBehalf.id, subject: onBehalf.subject || onBehalf.event, next_action: 'request' }} mode="request"
          api={onBehalfApi(onBehalf.id)} onClose={() => { setOnBehalf(null); reload() }} />
      )}
      {closing && <CloseDuty d={closing} onClose={() => setClosing(null)} onDone={() => { setClosing(null); reload() }} />}
      {noteFor && (
        <Modal title={T.debts.noteTitle(noteFor.student)} onClose={() => setNoteFor(null)}>
          <div className="faint">{T.debts.noteHint}</div>
          <ReasonBox label={T.debts.note} sendText={T.debts.save} onCancel={() => setNoteFor(null)}
            onSend={async (t) => { if (await act(() => post(`/students/${noteFor.student_id}/notes`, { text: t }), T.debts.noteSent)) setNoteFor(null) }} />
        </Modal>
      )}
      {assign && <GradAssign d={assign} onClose={() => { setAssign(null); reload() }} />}
    </div>
  )
}

type CloseKind = 'exemption' | 'alternative_work' | 'other'

/** סגירה ידנית של חובה (025): סוג הנימוק, ופירוט שחובה רק ב"אחר". */
export function CloseDuty({ d, onClose, onDone }: { d: any; onClose: () => void; onDone: () => void }) {
  const act = useAct()
  const [kind, setKind] = useState<CloseKind>('exemption')
  const [reason, setReason] = useState('')
  const needsText = kind === 'other'
  const [busy, once] = useOnce()  // לחיצה כפולה סוגרת פעם אחת (FIX67)
  return (
    <Modal title={T.debts.closeTitle(d.student)} onClose={onClose}>
      <div className="stack-sm">
        <div className="faint">{T.debts.closeHint}</div>
        <Seg<CloseKind> value={kind} onChange={setKind} options={[['exemption', T.debts.exemption], ['alternative_work', T.debts.alternativeWork], ['other', T.debts.other]]} />
        <Field label={needsText ? T.debts.detailRequired : T.debts.detailOptional}>
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        </Field>
        <div className="row">
          <button className="btn sm primary" disabled={(needsText && !reason.trim()) || busy} onClick={() => once(async () => {
            if (await act(() => post(`/duties/${d.id}/close`, { kind, reason: reason.trim() || null }), T.debts.closed)) onDone()
          })}>{T.debts.closeDuty}</button>
          <button className="btn sm ghost" onClick={onClose}>{T.debts.cancel}</button>
        </div>
      </div>
    </Modal>
  )
}

export function GradAssign({ d, onClose }: { d: any; onClose: () => void }) {
  const act = useAct()
  const { data } = useApi<any[]>(`/debts/${d.id}/slots`)
  const [slot, setSlot] = useState<number | null>(null)
  return (
    <Modal title={T.debts.assignTitle(d.student)} onClose={onClose}>
      <div className="stack">
        <div className="faint">{T.debts.assignHint}</div>
        <Field label={T.debts.makeupSlot}>
          <select value={slot ?? ''} onChange={(e) => setSlot(Number(e.target.value))}>
            <option value="">{T.debts.chooseSlot}</option>
            {data?.map((s) => <option key={s.id} value={s.id}><HDate d={s.date} /> {s.time}{s.needs_approval ? T.debts.needsApproval : ''}</option>)}
          </select>
        </Field>
        <button className="btn primary" disabled={!slot} onClick={async () => {
          if (await act(() => post(`/graduates/${d.student_id}/assign`, { request_id: d.active_request.id, slot_id: slot }), T.debts.assigned)) onClose()
        }}>{T.debts.assign}</button>
      </div>
    </Modal>
  )
}
