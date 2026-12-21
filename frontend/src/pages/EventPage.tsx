import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { del, downloadFile, errorText, post, ApiError } from '../api'
import FileUpload from '../components/FileUpload'
import { type Candidate } from '../components/ParticipantsPicker'
import { useAuth } from '../auth'
import { long, short, todayIso } from '../dates'
import { DateInput, HDate } from '../components/HDate'
import { BEFORE_PUBLISH, eventStatusTag } from '../eventStatus'
import { askExceptionalDay, needsExceptionalConfirm } from '../exceptionalDay'
import { durationText, moveRulesText } from '../eventForm'
import { useApi } from '../hooks'
import { EXAM_TYPES, Empty, Field, Icon, Loading, Modal, Phone, ReasonBox, TypeTag, useAct, useOnce, useToast } from '../ui'
import '../design-staff-events.css'
import { StaffHead } from '../components/StaffUI'
import { Alternatives, ClashPanel, FindingList, type Analysis } from '../components/ClashPanel'
import ChainOptions from '../components/ChainOptions'
import { type ChainOption, type KodeshMakeup, kodeshNote } from '../chain'
import LoadCalendar from '../components/LoadCalendar'
import { maskNationalId } from '../nationalId'
import { cancelNotes, dateChangeNotes, isExternal, listChangeMessage } from '../publishedChanges'
import { T } from '../texts'
import { EditDetails } from './EditDetails'
import { History } from './EventHistory'
import { EventAttendance } from './EventAttendance'
import { emptyForm, formPayload, formValid, kindOf, PostponeFields, type PostponeForm } from './student/PostponeFields'

type Tab = 'details' | 'students' | 'attendance' | 'files' | 'history'

export default function EventPage() {
  const { id } = useParams()
  const [sp, setSp] = useSearchParams()
  const { has } = useAuth()
  const act = useAct()
  const nav = useNavigate()
  const { data: e, error, reload } = useApi<any>(`/events/${id}`)
  const [tab, setTab] = useState<Tab>((sp.get('tab') as Tab) || 'details')
  const [modal, setModal] = useState<null | 'date' | 'cancel' | 'details' | 'publish'>(sp.get('change') ? 'date' : sp.get('publish') ? 'publish' : null)
  useEffect(() => { if (sp.get('tab')) setTab(sp.get('tab') as Tab) }, [sp])
  if (!e) return <Loading error={error} />

  const isExam = EXAM_TYPES.includes(e.type)
  const published = e.status === 'published'
  const before = BEFORE_PUBLISH.includes(e.status)
  const tabs: [Tab, string][] = [['details', T.eventPage.tabDetails]]
  if (e.full) {
    tabs.push(['students', T.eventPage.tabStudents(e.students_count)])
    // רק למי שהשרת מתיר (can_results, FIX67): תפקיד-על לבדו נותן צפייה מלאה, אבל לא את התוצאות
    if (isExam && published && e.can_results) tabs.push(['attendance', T.eventPage.tabAttendance])
    tabs.push(['files', T.eventPage.tabFiles])
    tabs.push(['history', T.eventPage.tabHistory])
  } else if (has('super_role')) tabs.push(['files', T.eventPage.superNotes])
  // לשונית מהקישור שלא קיימת, או שאין לה מקום באירוע הזה, פותחת את הפרטים ולא מסך ריק (FIX30)
  const current: Tab = tabs.some(([k]) => k === tab) ? tab : 'details'

  return (
    <div>
      <StaffHead
        title={e.title}
        sub={<span className="se-meta">
          <TypeTag type={e.type} label={e.type_label} />
          <span className={eventStatusTag(e.status)}>{e.status_label}</span>
          {e.moved && <span className="tag"><Icon name="moved" /> {T.eventPage.moved}</span>}
          {e.fixed && <span className="tag ink"><Icon name="lock" /> {T.eventPage.fixed}</span>}
          {e.source === 'import' && <span className="tag">{T.eventPage.imported}</span>}
          {e.typed_by && <span className="tag">{T.eventPage.typedBy} {e.typed_by}</span>}
        </span>}
      >
        {e.can_manage && <Link className="st-btn" to={`/events/new?copy=${e.id}`}>{T.eventPage.duplicate}</Link>}
        {e.can_manage && before && (
          <>
            <Link className="st-btn" to={`/events/${e.id}/edit`}>{T.eventPage.edit}</Link>
            {e.status !== 'pending_approval' && <button className="st-btn st-btn-primary" onClick={() => setModal('publish')}>{T.eventPage.publish}</button>}
            <button className="st-btn" onClick={async () => { if (await act(() => del(`/events/${e.id}`), T.eventPage.removed)) nav('/') }}>{T.eventPage.remove}</button>
          </>
        )}
        {e.can_manage && published && (
          <>
            <button className="st-btn" onClick={() => setModal('details')}>{T.eventPage.fixDetails}</button>
            {/* גם במבחן "קבוע": המרכזת מזיזה אותו בעצמה, "קבוע" רק מוציא אותו משרשרת ההחלפות (שאלה 2, החלטה 1432) */}
            {e.date >= todayIso() && <button className="st-btn st-btn-yellow" onClick={() => setModal('date')}>{isExternal(e) ? T.eventPage.externalMoved : T.eventPage.changeDate}</button>}
            <button className="st-btn st-btn-danger" onClick={() => setModal('cancel')}>{T.eventPage.cancelEvent}</button>
          </>
        )}
      </StaffHead>

      {e.needs_attention && <div className="banner"><Icon name="exception" /> {e.needs_attention}</div>}
      {e.status === 'draft' && e.can_manage && sp.get('draft_saved') && (
        <div className="banner" data-testid="draft-saved">
          <Icon name="exception" /> {T.draft.saved(e.title)}
          <span className="row" style={{ marginInlineStart: 12 }}>
            <button className="btn primary sm" onClick={() => setModal('publish')}>{T.draft.publish}</button>
            <button className="btn sm" onClick={async () => { if (await act(() => del(`/events/${e.id}`), T.draft.cancelled)) nav('/') }}>{T.draft.cancel}</button>
          </span>
        </div>
      )}
      <div className="se-bar se-bar-line" role="group" aria-label={T.stEvents.sectionsLabel}>
        {tabs.map(([k, l]) => (
          <button key={k} type="button" className={'st-filter' + (k === current ? ' st-filter-on' : '')} aria-pressed={k === current}
            onClick={() => { setTab(k); setSp({ tab: k }) }}>{l}</button>
        ))}
      </div>

      {current === 'details' && <Details e={e} reload={reload} />}
      {current === 'students' && <Students e={e} reload={reload} />}
      {current === 'attendance' && <EventAttendance eventId={e.id} />}
      {current === 'files' && <Files e={e} reload={reload} />}
      {current === 'history' && <History id={e.id} />}

      {modal === 'date' && <ChangeDate e={e} initialDate={sp.get('date') || ''} onClose={() => { setModal(null); reload() }} />}
      {modal === 'cancel' && <CancelEvent e={e} onClose={() => { setModal(null); reload() }} />}
      {modal === 'details' && <EditDetails e={e} onClose={() => { setModal(null); reload() }} />}
      {modal === 'publish' && <PublishDraft e={e} onClose={() => { setModal(null); reload() }} />}
    </div>
  )
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  if (v === null || v === undefined || v === '') return null
  return <><dt>{k}</dt><dd>{v}</dd></>
}

function Details({ e }: { e: any; reload: () => void }) {
  return (
    <div className="se-cols">
      <div className="st-card"><dl className="se-dl">
        <Row k={T.eventPage.date} v={<HDate d={e.date} long />} />
        <Row k={T.eventPage.time} v={<span className="num">{e.time}</span>} />
        <Row k={T.eventPage.subject} v={e.subject} />
        <Row k={T.eventPage.group} v={e.group} />
        <Row k={T.eventPage.studentsCount} v={<span className="num">{e.students_count}</span>} />
        <Row k={T.eventPage.blockedDays} v={(e.blocked_before || e.blocked_after) ? T.eventPage.blockedValue(e.blocked_before, e.blocked_after) : T.eventPage.none} />
        <Row k={T.eventPage.fixedOrFlexible} v={e.fixed ? T.eventPage.fixed : T.eventPage.flexible} />
        {e.partial_class && <Row k={T.eventPage.partialClass} v={T.eventPage.partialClassValue} />}
        <Row k={T.eventPage.coordinator} v={<span className="row">{e.owner.name} <Phone n={e.owner.phone} /></span>} />
        {e.full && (
          <>
            <Row k={T.eventPage.prepStart} v={e.prep_start && <HDate d={e.prep_start} long />} />
            <Row k={T.eventPage.duration} v={durationText(e.duration_minutes)} />
            <Row k={T.eventPage.teacher} v={e.teacher_name} />
            <Row k={T.eventPage.description} v={e.description && <span style={{ whiteSpace: 'pre-line' }}>{e.description}</span>} />
            <Row k={T.eventPage.internalNotes} v={e.internal_notes} />
            <Row k={T.eventPage.moveRules} v={moveRulesText(e)} />
          </>
        )}
      </dl>
        {!e.full && <div className="st-sub" style={{ marginTop: 14 }}>{T.eventPage.otherCoordinator}</div>}
      </div>
      {e.full && (
        <div className="se-side">
          <h3>{T.eventPage.requestsTitle}</h3>
          {!e.requests?.length && <Empty>{T.eventPage.noRequests}</Empty>}
          {e.requests?.map((r: any) => (
            <div key={r.id} className="se-req">
              <div className="se-req-head">
                <b>{(T.eventPage.requestKinds as Record<string, string>)[r.kind]}{r.new_value?.date ? T.eventPage.requestTo(short(r.new_value.date)) : ''}</b>
                <span className={'tag ' + (r.status === 'approved' ? 'ok' : r.status === 'pending' ? 'mark' : 'bad')}>
                  {(T.eventPage.requestStatuses as Record<string, string>)[r.status] || r.status}
                </span>
              </div>
              {r.reason && <div className="faint">{T.eventPage.reason} {r.reason}</div>}
              <Link to={`/approvals/${r.id}`}>{T.eventPage.toRequest}</Link>
              {r.approvers.map((a: any) => (
                <div key={a.name} className="se-approver">
                  <span>{a.name}{a.substitute ? T.eventPage.substitute(a.substitute) : ''}:</span>
                  <b>{a.decision === 'approved' ? T.eventPage.approved : a.decision === 'rejected' ? T.eventPage.rejected : T.eventPage.waiting}</b>
                  {a.note && <span className="faint">"{a.note}"</span>}
                  <Phone n={a.phone} />
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function Students({ e, reload }: { e: any; reload: () => void }) {
  const { has, me } = useAuth()
  const act = useAct()
  const toast = useToast()
  const [remove, setRemove] = useState<number[]>([])
  const [adding, setAdding] = useState(false)
  const [pp, setPp] = useState<number | null>(null)
  const [ppReason, setPpReason] = useState('')
  const [ppText, setPpText] = useState('')
  const [ppForm, setPpForm] = useState<PostponeForm>(emptyForm)
  const [ppBusy, ppOnce] = useOnce()
  // כמו במסך התלמידה (PostponeBox): "אחר" מחייב פירוט, והוא נשלח כ-reason_text (FIX67)
  const ppKind = kindOf(ppReason, me?.postpone_detail_kinds)
  const ppValid = ((!!ppReason && ppReason !== T.postponements.other) || !!ppText.trim()) && formValid(ppKind, ppForm)
  const canChange = e.can_manage && e.status === 'published'
  const active = e.participants.filter((p: any) => !p.manually_excluded)
  const send = async (add: number[], rem: number[], reason: string) => {
    const r = await act(() => post<any>(`/events/${e.id}/participants`, { add, remove: rem, reason }))
    if (r) { toast(listChangeMessage(r)); setRemove([]); setAdding(false); reload() }
  }
  return (
    <div className="stack">
      {canChange && (
        <div className="row">
          <button className="btn" onClick={() => setAdding(true)}>{T.eventPage.addStudents}</button>
          {remove.length > 0 && <span className="tag mark">{T.eventPage.markedForRemoval(remove.length)}</span>}
        </div>
      )}
      {remove.length > 0 && (
        <ReasonBox label={T.eventPage.changeReason} sendText={T.eventPage.removeFromList} onCancel={() => setRemove([])} onSend={(t) => send([], remove, t)} />
      )}
      <div>
        <table className="st-table">
          <thead><tr>{canChange && <th><span className="sr-only">{T.eventPage.removeFromList}</span></th>}<th>{T.eventPage.colName}</th><th>{T.eventPage.colId}</th><th>{T.eventPage.colHomeClass}</th><th>{T.eventPage.colState}</th>{has('secretary') && e.postponable && <th><span className="sr-only">{T.eventPage.postponeTitle}</span></th>}</tr></thead>
          <tbody>
            {e.participants.map((p: any) => (
              <tr key={p.student_id} className={p.manually_excluded ? 'dimmed' : undefined}>
                {canChange && <td>{!p.manually_excluded && <input type="checkbox" aria-label={T.eventPage.removeStudent(p.name)} checked={remove.includes(p.student_id)} onChange={(x) => setRemove(x.target.checked ? [...remove, p.student_id] : remove.filter((i) => i !== p.student_id))} />}</td>}
                <td>{p.name}</td>
                <td className="num">{maskNationalId(p.national_id)}</td>
                <td>{p.home_class}</td>
                <td>{p.manually_excluded ? <span className="tag">{T.participants.excluded}</span> : p.pending_add ? <span className="tag mark">{T.participants.pendingAdd}</span> : p.origin === 'manual' ? <span className="tag">{T.participants.manual}</span> : ''}</td>
                {has('secretary') && e.postponable && (
                  <td>{!p.manually_excluded && <button className="btn sm ghost" onClick={() => setPp(p.student_id)}>{T.eventPage.postponeFor}</button>}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="faint">{T.eventPage.activeCount(active.length)}</div>
      {adding && <AddStudents e={e} onClose={() => setAdding(false)} onSend={(ids, reason) => send(ids, [], reason)} />}
      {pp && (
        <Modal title={T.eventPage.postponeTitle} onClose={() => { setPp(null); setPpText(''); setPpForm(emptyForm) }}>
          <div className="stack">
            <div className="note">{T.eventPage.postponeNote}</div>
            <Field label={T.eventPage.postponeReason}>
              <select value={ppReason} onChange={(x) => setPpReason(x.target.value)}>
                <option value="">{T.eventPage.choose}</option>
                {me?.postpone_reasons.map((r) => <option key={r}>{r}</option>)}
              </select>
            </Field>
            <Field label={T.eventPage.postponeText}><textarea value={ppText} onChange={(x) => setPpText(x.target.value)} /></Field>
            <PostponeFields kind={ppKind} form={ppForm} onChange={setPpForm} />
            <button className="btn primary" disabled={!ppValid || ppBusy} onClick={() => ppOnce(async () => {
              const body = { event_id: e.id, student_id: pp, reason: ppReason || null, reason_text: ppText.trim() || null, ...formPayload(ppKind, ppForm) }
              if (await act(() => post('/me/postpone', body), T.eventPage.postponeSent)) { setPp(null); setPpText(''); setPpForm(emptyForm) }
            })}>{T.eventPage.send}</button>
          </div>
        </Modal>
      )}
    </div>
  )
}

function AddStudents({ e, onClose, onSend }: { e: any; onClose: () => void; onSend: (ids: number[], reason: string) => void }) {
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<number[]>([])
  // רק תלמידות מהקבוצות שבאחריות המרכזת האחראית (018)
  const { data } = useApi<Candidate[]>(`/events/${e.id}/candidates`)
  const inList = new Set(e.participants.filter((p: any) => !p.manually_excluded).map((p: any) => p.student_id))
  const shown = (data || []).filter((s) => !inList.has(s.student_id) && (!q.trim() || s.name.includes(q.trim()) || s.national_id.includes(q.trim())))
  return (
    <Modal title={T.participants.addModalTitle} onClose={onClose}>
      <div className="stack">
        <input type="search" aria-label={T.participants.search} placeholder={T.participants.search} value={q} onChange={(x) => setQ(x.target.value)} />
        <div style={{ maxHeight: 260, overflow: 'auto', columns: 2 }}>
          {shown.map((s) => (
            <label key={s.student_id} className="check" style={{ display: 'flex' }}>
              <input type="checkbox" checked={sel.includes(s.student_id)} onChange={(x) => setSel(x.target.checked ? [...sel, s.student_id] : sel.filter((i) => i !== s.student_id))} /> {s.name} <span className="faint">({s.groups.join(', ')})</span>
            </label>
          ))}
        </div>
        <div className="faint">{T.eventPage.addHint}</div>
        {sel.length > 0 && <ReasonBox label={T.eventPage.addReason(sel.length)} sendText={T.eventPage.add} onCancel={onClose} onSend={(t) => onSend(sel, t)} />}
      </div>
    </Modal>
  )
}

function Files({ e, reload }: { e: any; reload: () => void }) {
  const { has } = useAuth()
  const act = useAct()
  const form = useApi<any>(EXAM_TYPES.includes(e.type) && e.full ? `/events/${e.id}/makeup-form` : null)
  const [note, setNote] = useState('')
  return (
    <div className="se-cols">
      {e.full && (
        <div className="se-stack">
          <div className="se-box">
            <h3>{T.eventPage.attachments}</h3>
            {!e.files.length && <div className="faint">{T.eventPage.noFiles}</div>}
            {e.files.map((f: any) => (
              <div key={f.id} className="row">
                <button className="btn ghost" onClick={() => act(() => downloadFile(f.id))}><Icon name="file" /> {f.name}</button>
                {e.can_manage && <button className="btn sm ghost" onClick={async () => { if (await act(() => del(`/events/${e.id}/files/${f.id}`), T.eventEdit.fileRemoved)) reload() }}>{T.eventEdit.removeFile}</button>}
              </div>
            ))}
            {e.can_manage && <div style={{ marginTop: 10 }}><FileUpload path={`/events/${e.id}/files`} onUploaded={reload} /></div>}
          </div>
          {EXAM_TYPES.includes(e.type) && (
            <div className="se-box">
              <h3>{T.eventPage.makeupForm}</h3>
              <p className="faint" style={{ marginTop: 0 }}>{T.eventPage.makeupFormHint}</p>
              {form.data ? (
                <div className="row"><button className="btn ghost" onClick={() => act(() => downloadFile(form.data.file.id))}><Icon name="file" /> {form.data.file.name}</button><span className="faint">{T.eventPage.uploaded} <HDate at={form.data.uploaded_at} />{form.data.uploaded_by ? ` · ${form.data.uploaded_by}` : ''}</span></div>
              ) : <div className="note">{T.eventPage.noForm}</div>}
              {/* לפי השרת (can_upload_form, FIX67), גם כשעדיין אין טופס */}
              {e.can_upload_form && <div style={{ marginTop: 10 }}><FileUpload path={`/events/${e.id}/makeup-form`} extensions={['.pdf', '.docx']} onUploaded={form.reload} /></div>}
            </div>
          )}
        </div>
      )}
      <div className="se-box stack-sm">
        <h3>{T.eventPage.superNotes}</h3>
        {!e.notes?.length && <div className="faint">{T.eventPage.noNotes}</div>}
        {e.notes?.map((n: any, i: number) => (
          <div key={i} className="note plain"><b>{n.author}</b> · <span className="faint"><HDate at={n.created_at} /></span><div>{n.text}</div></div>
        ))}
        {has('super_role') && (
          <div className="stack-sm">
            <textarea aria-label={T.eventPage.notePlaceholder} placeholder={T.eventPage.notePlaceholder} value={note} onChange={(x) => setNote(x.target.value)} />
            <button className="st-btn st-btn-primary" disabled={!note.trim()} onClick={async () => { if (await act(() => post(`/events/${e.id}/notes`, { text: note }), T.eventPage.noteSaved)) { setNote(''); reload() } }}>{T.eventPage.saveNote}</button>
          </div>
        )}
      </div>
    </div>
  )
}

function ChangeDate({ e, onClose, initialDate = '' }: { e: any; onClose: () => void; initialDate?: string }) {
  const act = useAct()
  const [d, setD] = useState(initialDate)
  const [reason, setReason] = useState('')
  const [urgent, setUrgent] = useState(false)
  const [pv, setPv] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    setPv(null)
    if (!d) return
    post(`/events/${e.id}/change-date/preview`, { date: d }).then(setPv).catch((x: ApiError) => setPv({ rule_error: x.message, findings: [] }))
  }, [d, e.id])
  const send = async (send_request: boolean, confirm_friday = false) => {
    setBusy(true)
    const r = await act(() => post(`/events/${e.id}/change-date`, { date: d, reason, send_request, urgent, confirm_friday }))
    setBusy(false)
    // FIX36: הזזה ליום שישי רק במקרה חריג – שואלות ושולחות שוב עם האישור (החלטה 1060)
    if (needsExceptionalConfirm(r)) {
      if (askExceptionalDay(r.exceptional_day)) await send(send_request, true)
      return
    }
    if (r?.saved) onClose()
  }
  const sendChain = async (c: ChainOption) => {
    setBusy(true)
    const ok = await act(() => post(`/events/${e.id}/chain`, { steps: c.steps, reason, urgent }), T.eventPage.chainSent)
    setBusy(false)
    if (ok) onClose()
  }
  return (
    <Modal title={T.eventPage.dateTitle(e.title)} onClose={onClose} wide>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 340px', gap: 20 }}>
        <div className="stack">
          <div className="form-grid">
            <Field label={T.eventPage.currentDate}><input type="text" value={long(e.date)} disabled /></Field>
            <Field label={T.eventPage.newDate}><DateInput value={d} onChange={(x) => setD(x.target.value)} /></Field>
            <Field label={T.eventPage.reasonRequired} className="full"><textarea value={reason} onChange={(x) => setReason(x.target.value)} style={{ minHeight: 60 }} /></Field>
          </div>
          {pv?.rule_error && <div className="note bad">{pv.rule_error}</div>}
          {pv?.exceptional_day && <div className="note">{T.exceptionalDay.note(pv.exceptional_day.message_he)}</div>}
          {pv && !pv.rule_error && (
            <>
              <div className="note plain">
                {T.eventPage.moveAffects} <b className="num">{pv.students}</b> {T.eventPage.studentsNotified}
                {pv.adjacent?.length > 0 && <div style={{ marginTop: 6 }}>{T.eventPage.adjacentUpdate} {pv.adjacent.map((a: any) => T.eventPage.adjacentItem(a.coordinator, a.event, short(a.date), a.common)).join(' · ')}</div>}
              </div>
              {dateChangeNotes(e, d, pv).map((n, i) => <div key={i} className={n.tone === 'plain' ? 'note plain' : 'note'}>{n.text}</div>)}
              {pv.findings.length > 0 && <FindingList findings={pv.findings} />}
              {/* FIX69: מבחן קודש באותו יום – התלמידות המשותפות עוברות להשלמה שלו, כמו בשרשרת */}
              {(pv.kodesh_makeups || []).map((k: KodeshMakeup) => <div key={k.event_id} className="note" data-testid="kodesh-makeup">{kodeshNote(k, short)}</div>)}
              <Alternatives a={pv} onPick={setD} />
              {pv.has_clash && !isExternal(e) && (
                <ChainOptions chains={pv.chains || []} ceiling={pv.chain_ceiling} explanation={pv.chain_explanation}
                  canSend={!!reason.trim()} busy={busy} onSend={sendChain} />
              )}
              <div className="row">
                {(pv.has_clash || pv.needs_request) && !isExternal(e) ? (
                  <>
                    <button className="btn primary" disabled={busy || !reason.trim()} onClick={() => send(true)}>{T.eventPage.sendRequestTo(pv.needs_approval_from)}</button>
                    <label className="check"><input type="checkbox" checked={urgent} onChange={(x) => setUrgent(x.target.checked)} /> {T.eventPage.urgent}</label>
                  </>
                ) : (
                  <button className="btn primary" disabled={busy || !reason.trim()} onClick={() => send(false)}>{T.eventPage.saveNewDate}</button>
                )}
              </div>
            </>
          )}
        </div>
        <LoadCalendar query={{ eventId: e.id }} value={d} onPick={setD} />
      </div>
    </Modal>
  )
}

function CancelEvent({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const { data } = useApi<any>(`/events/${e.id}/cancel/preview`)
  return (
    <Modal title={T.eventPage.cancelTitle(e.title)} onClose={onClose}>
      <div className="stack">
        {data && (
          <div className="note">
            <b className="num">{data.students}</b> {T.eventPage.cancelNotified}
            {data.adjacent?.length > 0 && <div>{T.eventPage.adjacent} {data.adjacent.map((a: any) => `${a.coordinator} (${a.event})`).join(', ')}</div>}
            {cancelNotes(data).map((n, i) => <div key={i} style={{ marginTop: 6 }}>{n.text}</div>)}
          </div>
        )}
        <ReasonBox label={T.eventPage.cancelReason} danger sendText={T.eventPage.cancelEvent} onCancel={onClose}
          onSend={async (t) => { if (await act(() => post(`/events/${e.id}/cancel`, { reason: t }), T.eventPage.cancelled)) onClose() }} />
      </div>
    </Modal>
  )
}

function PublishDraft({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const nav = useNavigate()
  const [a, setA] = useState<Analysis | null>(null)
  const [urgent, setUrgent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [fridayOk, setFridayOk] = useState(false) // FIX36: אושר כמקרה חריג (נשלח שוב עם כל המשך)
  // תשובת השרת: מקרה חריג (FIX36) – שואלים ושולחים שוב עם האישור; נשמר – סוגרים; אחרת – מציגים את הניתוח
  const handle = async (r: any, extra: any) => {
    if (needsExceptionalConfirm(r)) {
      if (askExceptionalDay(r.exceptional_day)) {
        setFridayOk(true)
        await run({ ...extra, confirm_friday: true })
      } else onClose()
      return
    }
    if (r.saved) onClose()
    else setA(r)
  }
  // הבדיקה הראשונה רצה בלי act: שגיאה מוצגת בתוך החלונית ולא משאירה אותה על "בודקת מול הלוח…" (FIX30)
  useEffect(() => {
    post<any>(`/events/${e.id}/publish`, {})
      .then((r) => handle(r, {}))
      .catch((x) => setFailed(errorText(x)))
  }, []) // eslint-disable-line
  const run = async (extra: any = {}) => {
    setBusy(true)
    const r = await act(() => post<any>(`/events/${e.id}/publish`, fridayOk ? { ...extra, confirm_friday: true } : extra))
    setBusy(false)
    if (!r) return
    await handle(r, extra)
  }
  return (
    <Modal title={T.eventPage.publish} onClose={onClose}>
      {failed ? <div className="note bad" role="alert">{failed}</div> : !a ? <div className="empty">{T.eventPage.checking}</div> : (
        <ClashPanel a={a} urgent={urgent} setUrgent={setUrgent} busy={busy} onPick={(d) => nav(`/events/${e.id}/edit?date=${d}`)}
          onSend={() => run({ send_request: true, urgent })} onConfirmLoad={() => run({ confirm_load: true })} onBack={onClose} />
      )}
    </Modal>
  )
}
