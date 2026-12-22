import { useState } from 'react'
import { errorText, post } from '../api'
import { useAuth } from '../auth'
import { BulkBar, BulkSummary, SelectAllBox, SelectBox, runBulk, useSelection, type BulkSummaryData } from '../components/BulkActions'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Field, Loading, Modal, ReasonBox, Seg, useAct, useOnce, useToast } from '../ui'
import { Chip, StaffEmpty, StaffHead, StaffPanel, StaffRow, StatTiles, usePaged, type Tone } from '../components/StaffUI'
import '../design-staff-students.css'
import { maskNationalId } from '../nationalId'
import { DayDialog, onBehalfApi } from './student/StudentMakeups'
import { T } from '../texts'

const B = T.bulk

/** U9 (#448): חובה שהמזכירות יכולה לשבץ ליום – כמו הכפתורים הבודדים: בלי בקשה פעילה, או בוגרת שממתינה ליום */
const assignable = (d: any) => (!d.active_request && ['open', 'in_progress'].includes(d.status)) ||
  (d.student_status === 'graduate' && d.active_request?.status === 'awaiting_session_choice')

export default function Debts({ mine }: { mine?: boolean }) {
  const { has, me } = useAuth()
  const act = useAct()
  const [status, setStatus] = useState('open')
  const [subject, setSubject] = useState('')
  const [q, setQ] = useState('')
  const [tab, setTab] = useState('all')
  const base = useApi<any>('/basedata')
  const { data, error, reload } = useApi<any[]>(`/debts?status=${status}${subject ? `&subject_id=${subject}` : ''}`)
  const [closing, setClosing] = useState<any>(null)
  const [noteFor, setNoteFor] = useState<any>(null)
  const [assign, setAssign] = useState<any>(null)
  const [onBehalf, setOnBehalf] = useState<any>(null)  // FIX7: בשם התלמידה – יום וסיבה, כמו אצל התלמידה
  const subjects = (base.data?.subjects || []).filter((s: any) => !mine || me?.subjects.some((m) => m.id === s.id))
  const rows = (data || []).filter((d) => !q || d.student.includes(q) || d.national_id.includes(q))
  const bulkOn = has('secretary')
  const assignIds = bulkOn ? rows.filter(assignable).map((d) => d.id) : []
  const sel = useSelection(assignIds)
  const [bulkAssign, setBulkAssign] = useState(false)
  const [summary, setSummary] = useState<BulkSummaryData | null>(null)

  const X = T.staffStudents
  const noReq = rows.filter((d) => !d.active_request).length
  const inProg = rows.length - noReq
  const pct = (n: number) => (rows.length ? Math.round((n / rows.length) * 100) : 0)
  const gradCount = rows.filter((d) => d.student_status === 'graduate').length
  const shown = tab === 'norequest' ? rows.filter((d) => !d.active_request) : tab === 'progress' ? rows.filter((d) => d.active_request) : tab === 'grads' ? rows.filter((d) => d.student_status === 'graduate') : rows
  const { pageItems, pager } = usePaged(shown, undefined, `${tab}|${status}|${subject}|${q}`)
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
      {!data ? <Loading error={error} /> : (
        <StaffPanel label={X.debtsListLabel} activeTab={tab} onTab={setTab} pager={pager}
          tabs={[
            { key: 'all', label: X.debtsTabAll, count: rows.length },
            { key: 'norequest', label: X.debtsTabNoRequest, count: noReq },
            { key: 'progress', label: X.debtsTabProgress, count: inProg },
            { key: 'grads', label: X.debtsTabGrads, count: gradCount },
          ]}
          empty={<StaffEmpty title={T.debts.empty} />}>
          {bulkOn && assignIds.length > 0 && <label className="st-item-all"><SelectAllBox sel={sel} ids={assignIds} /> {B.selectAll}</label>}
          {pageItems.length ? pageItems.map((d, i) => (
            <StaffRow key={d.id} name={bulkOn && assignIds.includes(d.id) ? <><SelectBox sel={sel} id={d.id} name={d.student} /> {d.student}</> : d.student} avatar={d.student.trim().charAt(0)} avatarIdx={i} hot={d.active_request?.status === 'awaiting_session_choice'}
              sub={<>
                {[d.home_class, d.event, d.subject].filter(Boolean).join(' · ')} · <HDate d={d.event_date} />{' · '}{d.reason_label}
                <span className="sx-id"> · {maskNationalId(d.national_id)}</span>
                {d.close_reason && <> · {d.close_reason}</>}
                {' · '}{d.active_request
                  ? <>{d.active_request.status_label}{d.active_request.slot && <> {T.debts.slot} <HDate d={d.active_request.slot.date} /> {d.active_request.slot.time}</>} · {T.debts.attempt} {d.active_request.attempt}</>
                  : T.debts.noRequest}
              </>}
              chips={<>
                {d.student_status === 'graduate' && <Chip tone="yellow">{T.debts.graduate}</Chip>}
                <Chip tone={stateTone(d)}>{d.status_label}</Chip>
              </>}
              action={<span className="st-cell-actions">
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
              </span>} />
          )) : undefined}
        </StaffPanel>
      )}
      <BulkBar sel={sel} matching={assignIds}>
        <button className="btn sm mark" onClick={() => setBulkAssign(true)}>{B.assign}</button>
      </BulkBar>
      {bulkAssign && (
        <BulkAssign ids={sel.ids} onClose={() => setBulkAssign(false)}
          onDone={(res) => { setBulkAssign(false); setSummary(res); sel.clear(); reload() }} />
      )}
      {summary && (
        <BulkSummary summary={summary} line={B.assigned} names={Object.fromEntries((data || []).map((d) => [d.id, `${d.student} · ${d.event}`]))}
          onClose={() => setSummary(null)} />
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

/** U9 (#448): שיבוץ כל החובות הנבחרות ליום השלמה אחד. השרת בודק לכל חובה שהיום כולל את המבחן ושיש מקום פנוי. */
function BulkAssign({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: (r: BulkSummaryData) => void }) {
  const toast = useToast()
  const sessions = useApi<any[]>('/makeup-sessions?status=upcoming')
  // רשימת הסיבות – כמו בבקשה בשם התלמידה (FIX7)
  const opts = useApi<{ reasons: string[]; other_reason: string }>(`/makeup-requests/duties/${ids[0]}/slots`)
  const [slot, setSlot] = useState('')
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  const [busy, once] = useOnce()
  const needsText = !reason || reason === opts.data?.other_reason
  const ready = !!slot && (!needsText || !!text.trim())
  const send = () => once(async () => {
    try {
      onDone(await runBulk('/duties/bulk-assign', ids, { slot_id: Number(slot), reason: reason || null, reason_text: text.trim() || null }))
    } catch (e) {
      toast(errorText(e), true)
    }
  })
  return (
    <Modal title={B.assignTitle(ids.length)} onClose={onClose}>
      <div className="stack-sm">
        <div className="faint">{B.assignHint}</div>
        <Field label={B.day}>
          <select value={slot} onChange={(e) => setSlot(e.target.value)}>
            <option value="">{B.chooseDay}</option>
            {sessions.data?.map((s) => (
              <option key={s.id} value={s.id}><HDate d={s.date} /> {s.time} · {[...s.subjects.map((x: any) => x.name), ...s.events.map((x: any) => x.title)].join(', ')}</option>
            ))}
          </select>
        </Field>
        <Field label={B.reason}>
          <select value={reason} onChange={(e) => setReason(e.target.value)}>
            <option value="">{B.chooseReason}</option>
            {opts.data?.reasons.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </Field>
        <Field label={B.reasonText}>
          <textarea value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <div className="row">
          <button className="btn sm primary" disabled={!ready || busy} onClick={send}>{busy ? B.working : B.assignSend}</button>
          <button className="btn sm ghost" onClick={onClose}>{B.cancel}</button>
        </div>
      </div>
    </Modal>
  )
}
