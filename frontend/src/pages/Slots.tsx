// מועדי השלמה (M2, #147): רשימה עם סינון, יצירה ופרסום, שינוי עם תצוגת השפעה, ביטול, הערות וטופסי מבחן.
// השרת: /api/makeup-sessions (routers/makeup_sessions.py), כולל תוצאות, ערכת PDF ורשימת נבחנות (M5, #158).
import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, download, patch, post } from '../api'
import { useAuth } from '../auth'
import { dateTime, long } from '../dates'
import { DateInput, HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Field, Icon, Loading, Modal, PageHead, ReasonBox, Seg, useAct, useOnce } from '../ui'
import FileUpload from '../components/FileUpload'
import { KitButton, ResultActions, ResultsByIdCard } from '../components/SessionResults'
import { DayPrintButton } from '../components/DayPrint'
import { ImportPreview } from '../components/ImportPreview'
import { maskNationalId } from '../nationalId'

const S = T.sessions
type Status = 'upcoming' | 'past' | 'cancelled' | 'all'

export type Who = { request_id: number; student: string; event: string; status_label: string }
export type Impact = { date_changed: boolean; targets_changed: boolean; notified: Who[]; released: Who[]; over_limit: Who[]; pending_released: Who[] }

/** הכתובת של רשימת המועדים לפי הסינון (מיוצא לבדיקה). */
export function sessionsQuery(f: { status: Status; subject: string; from: string; to: string }) {
  const q = new URLSearchParams({ status: f.status })
  if (f.subject) q.set('subject_id', f.subject)
  if (f.from) q.set('date_from', f.from)
  if (f.to) q.set('date_to', f.to)
  return `/makeup-sessions?${q}`
}

/** שורות הסיכום של תצוגת ההשפעה לפני שינוי (מיוצא לבדיקה). */
export function impactLines(i: Impact): string[] {
  const out: string[] = []
  if (i.notified.length) out.push(S.impact.notified(i.notified.length))
  if (i.released.length) out.push(S.impact.released(i.released.length))
  if (i.pending_released.length) out.push(S.impact.pendingReleased(i.pending_released.length))
  if (i.over_limit.length) out.push(S.impact.overLimit(i.over_limit.length))
  return out.length ? out : [S.impact.none]
}

const statusTag = (s: string) => (s === 'cancelled' ? 'bad' : s === 'held' ? 'mark' : s === 'changed' ? 'warn' : 'ok')

export function Slots() {
  const { has } = useAuth()
  const base = useApi<any>('/basedata')
  const [f, setF] = useState({ status: 'upcoming' as Status, subject: '', from: '', to: '' })
  const { data, error, reload } = useApi<any[]>(sessionsQuery(f))
  const [creating, setCreating] = useState(false)
  return (
    <div>
      <PageHead title={S.title} sub={S.sub}>
        {has('secretary') && <button className="btn primary" onClick={() => setCreating(true)}><Icon name="plus" /> {S.create}</button>}
      </PageHead>
      <div className="row wrap" style={{ gap: 10, marginBottom: 16 }}>
        <Seg value={f.status} onChange={(status) => setF({ ...f, status })}
          options={[['upcoming', S.filters.upcoming], ['past', S.filters.past], ['cancelled', S.filters.cancelled], ['all', S.filters.all]]} />
        <select aria-label={S.filters.subject} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })}>
          <option value="">{S.filters.allSubjects}</option>
          {base.data?.subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <label className="row" style={{ gap: 6 }}>{S.filters.from}<DateInput value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></label>
        <label className="row" style={{ gap: 6 }}>{S.filters.to}<DateInput value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></label>
      </div>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{S.empty}</Empty> : (
        <div className="grid3">
          {data.map((s) => (
            <Link key={s.id} to={`/slots/${s.id}`} className={'card' + (s.status === 'cancelled' ? ' dimmed' : '')} style={{ textDecoration: 'none', color: 'inherit' }}>
              <div className="row spread">
                <h3><HDate d={s.date} long /></h3>
                <span className="num" style={{ fontSize: 22 }}>{s.time}</span>
              </div>
              <div className="row wrap" style={{ margin: '8px 0', gap: 6 }}>
                {s.subjects.map((x: any) => <span key={x.id} className="tag">{x.name}</span>)}
                {s.events.map((x: any) => <span key={x.id} className="tag dashed">{x.title}</span>)}
              </div>
              <div className="row spread">
                <span className={'tag ' + statusTag(s.status)}>{s.status_label}</span>
                <span><b className="num">{s.count}</b> {S.placed}{s.pending ? <> · <b className="num">{s.pending}</b> {S.waiting}</> : null}</span>
              </div>
            </Link>
          ))}
        </div>
      )}
      {creating && <SessionForm onClose={(saved) => { setCreating(false); if (saved) reload() }} />}
    </div>
  )
}

function SessionForm({ session, onClose }: { session?: any; onClose: (saved: boolean) => void }) {
  const act = useAct()
  const base = useApi<any>('/basedata')
  const exams = useApi<any[]>('/makeup-sessions/exam-options')
  const [date, setDate] = useState(session?.date || '')
  const [time, setTime] = useState(session?.time || '14:30')
  const [subs, setSubs] = useState<number[]>(session?.subjects.map((s: any) => s.id) || [])
  const [evs, setEvs] = useState<number[]>(session?.events.map((e: any) => e.id) || [])
  const [reason, setReason] = useState('')
  const [impact, setImpact] = useState<Impact | null>(null)
  const body = { date, time, subject_ids: subs, event_ids: evs }
  const toggle = (list: number[], set: (v: number[]) => void, id: number, on: boolean) => { set(on ? [...list, id] : list.filter((x) => x !== id)); setImpact(null) }
  // מבחנים שכבר במועד מוצגים גם אם אין להם עוד חובות פתוחות
  const examRows = [...(exams.data || []), ...(session?.events || []).filter((e: any) => !(exams.data || []).some((x) => x.id === e.id))]
  // נעילה בזמן שבקשה רצה (FIX31, #282): לחיצה כפולה על "פרסום המועד" יצרה שני מועדים, שתי סדרות התראות ושני שיבוצים.
  // ה-ref חוסם גם לחיצה שנייה שמגיעה לפני שהכפתור הספיק להיות מושבת.
  const [busy, setBusy] = useState(false)
  const running = useRef(false)
  const locked = async (f: () => Promise<void>) => {
    if (running.current) return
    running.current = true
    setBusy(true)
    try { await f() } finally { running.current = false; setBusy(false) }
  }
  const save = () => locked(async () => {
    const ok = session
      ? await act(() => patch(`/makeup-sessions/${session.id}`, { ...body, reason }), S.changed)
      : await act(() => post('/makeup-sessions', body), S.published)
    if (ok) onClose(true)
  })
  const preview = () => locked(async () => {
    const r = await act(() => post<Impact>(`/makeup-sessions/${session.id}/preview`, body))
    if (r) setImpact(r)
  })
  return (
    <Modal title={session ? S.editTitle : S.createTitle} onClose={() => onClose(false)} wide>
      <div className="stack">
        <div className="form-grid">
          <Field label={S.date}><DateInput value={date} onChange={(e) => { setDate(e.target.value); setImpact(null) }} /></Field>
          <Field label={S.time}><input type="time" value={time} onChange={(e) => { setTime(e.target.value); setImpact(null) }} /></Field>
        </div>
        <Field as="group" label={S.subjects} hint={S.examsHint}>
          <div style={{ columns: 2 }}>
            {base.data?.subjects.filter((s: any) => s.active !== false || subs.includes(s.id)).map((s: any) => (
              <label key={s.id} className="check" style={{ display: 'flex' }}>
                <input type="checkbox" checked={subs.includes(s.id)} onChange={(e) => toggle(subs, setSubs, s.id, e.target.checked)} /> {s.name}
              </label>
            ))}
          </div>
        </Field>
        <Field as="group" label={S.exams}>
          {!examRows.length ? <div className="faint">{S.noExams}</div> : (
            <div style={{ maxHeight: 180, overflow: 'auto' }}>
              {examRows.map((e: any) => (
                <label key={e.id} className="check" style={{ display: 'flex' }}>
                  <input type="checkbox" checked={evs.includes(e.id)} onChange={(x) => toggle(evs, setEvs, e.id, x.target.checked)} />
                  {e.title} <span className="faint">· <HDate d={e.date} long />{e.subject ? ` · ${e.subject}` : ''}{e.open_duties ? ` · ${e.open_duties}` : ''}</span>
                </label>
              ))}
            </div>
          )}
        </Field>
        {session && (
          <>
            <Field label={S.reason}><textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            <div className="row wrap">
              <button className="btn" disabled={busy || !date || (!subs.length && !evs.length)} onClick={preview}>{S.preview}</button>
            </div>
            {impact && (
              <div className="note" role="status">
                <b>{S.impact.title}</b>
                <ul>{impactLines(impact).map((l) => <li key={l}>{l}</li>)}</ul>
                {[...impact.released, ...impact.pending_released, ...impact.over_limit].map((w) => <div key={w.request_id} className="faint">{w.student} · {w.event}</div>)}
              </div>
            )}
          </>
        )}
        <button className="btn primary" disabled={busy || !date || (!subs.length && !evs.length) || (session && !reason.trim())} onClick={save}>
          {session ? S.saveChange : S.publish}
        </button>
      </div>
    </Modal>
  )
}

function FormsCard({ s, reload }: { s: any; reload: () => void }) {
  return (
    <div className="card stack-sm">
      <h3>{S.forms}</h3>
      <div className="faint">{S.formsHint}</div>
      {!s.forms.length && <div className="faint">{S.noForms}</div>}
      {s.forms.map((f: any) => (
        <div key={f.event_id} className="note plain">
          <div className="row spread">
            <Link to={`/events/${f.event_id}`}><b>{f.event}</b></Link>
            <span className="faint">{S.examineesCount(f.examinees)}</span>
          </div>
          {f.form ? (
            <div>
              <span className="tag ok">{f.form.file.name}</span>
              <div className="faint">{S.formBy(f.form.uploaded_by, dateTime(f.form.uploaded_at))}</div>
            </div>
          ) : <span className="tag bad">{S.formMissing}</span>}
          {f.can_upload && (
            <div style={{ marginTop: 6 }}>
              <FileUpload path={`/events/${f.event_id}/makeup-form`} extensions={['.pdf', '.docx']}
                label={f.form ? S.replace : S.upload} done={S.uploaded} onUploaded={reload} />
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

export function SlotPage() {
  const { id } = useParams()
  const { has } = useAuth()
  const act = useAct()
  const { data: s, error, reload } = useApi<any>(`/makeup-sessions/${id}`)
  const [edit, setEdit] = useState(false)
  const [cancel, setCancel] = useState(false)
  const [comment, setComment] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<any>(null)
  const [commenting, once] = useOnce()
  if (!s) return <Loading error={error} />
  const importResults = async () => {
    if (!file) return
    const fd = new FormData()
    fd.append('kind', 'makeup_results'); fd.append('context', JSON.stringify({ slot_id: s.id })); fd.append('file', file)
    setPreview(await act(() => api('/imports/preview', { form: fd })))
  }
  const sec = has('secretary')
  // מרכזת מתקנת תוצאה במקצוע שלה (FIX54): עמודת התוצאה מוצגת לה רק כשיש מה לתקן
  const canFix = !sec && s.examinees.some((x: any) => x.correctable)
  return (
    <div>
      <PageHead title={`${S.title} · ${long(s.date)} · ${s.time}`} sub={<span className="row wrap" style={{ gap: 6 }}>
        <span className={'tag ' + statusTag(s.status)}>{s.status_label}</span>
        {s.subjects.map((x: any) => <span key={x.id} className="tag">{x.name}</span>)}
        {s.events.map((x: any) => <span key={x.id} className="tag dashed">{x.title}</span>)}
        {s.reason && <span className="faint">{S.lastReason} {s.reason}</span>}
      </span>}>
        {has('coordinator', 'secretary') && <KitButton sessionId={s.id} />}
        {has('coordinator', 'secretary', 'super_role') && <DayPrintButton sessionId={s.id} />}
        {has('coordinator', 'secretary') && <button className="btn" onClick={() => act(() => download(`/makeup-sessions/${s.id}/examinees.xlsx`, S.examineesFile(s.date)))}>{S.results.examineesExcel}</button>}
        {sec && s.editable && <button className="btn" onClick={() => setEdit(true)}>{S.change}</button>}
        {sec && s.editable && <button className="btn danger" onClick={() => setCancel(true)}>{S.cancel}</button>}
      </PageHead>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 340px', gap: 22, alignItems: 'start' }}>
        <div className="stack">
          {!s.examinees.length ? <Empty>{S.noExaminees}</Empty> : (
            <div className="t-wrap">
              <table className="t">
                <thead><tr><th>{S.cols.student}</th><th>{S.cols.subject}</th><th>{S.cols.exam}</th><th>{S.cols.teacher}</th><th>{S.cols.form}</th><th>{S.cols.status}</th>{(sec || canFix) && <th>{S.cols.result}</th>}</tr></thead>
                <tbody>
                  {s.examinees.map((x: any) => (
                    <tr key={x.request_id}>
                      <td>{x.student}<div className="faint num">{maskNationalId(x.national_id)}</div></td>
                      <td>{x.subject || <span className="faint">—</span>}</td>
                      <td><Link to={`/events/${x.event_id}`}>{x.event}</Link></td>
                      <td>{x.teacher}</td>
                      <td>{x.has_form ? <span className="tag ok">{S.hasForm}</span> : <span className="tag bad">{S.noForm}</span>}</td>
                      <td>{x.status_label}{x.result_note && <div className="faint">{x.result_note}</div>}</td>
                      {sec && <td style={{ whiteSpace: 'nowrap' }}><ResultActions sessionId={s.id} x={x} open={s.results_open} onDone={reload} /></td>}
                      {canFix && <td style={{ whiteSpace: 'nowrap' }}>{x.status !== 'placed' && <ResultActions sessionId={s.id} x={x} open={s.results_open} onDone={reload} />}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {sec && <ResultsByIdCard sessionId={s.id} open={s.results_open} onDone={reload} events={s.events} />}
          {sec && (
            <div className="card flat row wrap">
              <b>{S.resultsFromFile}</b>
              <button className="btn sm" onClick={() => act(() => download(`/makeup-sessions/${s.id}/results-template.xlsx`, S.resultsFile(s.date)))}>{S.resultsTemplate}</button>
              <input type="file" accept=".xlsx" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <button className="btn sm" disabled={!file} onClick={importResults}>{S.resultsPreview}</button>
            </div>
          )}
          {preview && <ImportPreview p={preview} onDone={() => { setPreview(null); reload() }} />}
        </div>
        <div className="stack">
          <FormsCard s={s} reload={reload} />
          <div className="card stack-sm">
            <h3>{S.comments}</h3>
            {!s.comments.length && <div className="faint">{S.noComments}</div>}
            {s.comments.map((c: any) => <div key={c.id} className="note plain"><b>{c.user}</b> <span className="faint"><HDate at={c.at} /></span><div>{c.text}</div></div>)}
            {has('coordinator', 'secretary') && (
              <>
                <textarea placeholder={S.commentPlaceholder} value={comment} onChange={(e) => setComment(e.target.value)} />
                <button className="btn sm primary" disabled={commenting || !comment.trim()} onClick={() => once(async () => { if (await act(() => post(`/makeup-sessions/${s.id}/comments`, { text: comment }))) { setComment(''); reload() } })}>{S.addComment}</button>
              </>
            )}
          </div>
        </div>
      </div>
      {edit && <SessionForm session={s} onClose={(saved) => { setEdit(false); if (saved) reload() }} />}
      {cancel && (
        <Modal title={S.cancelTitle} onClose={() => setCancel(false)}>
          <div className="note">{S.cancelNote}</div>
          <ReasonBox label={S.reason} danger sendText={S.cancel} onCancel={() => setCancel(false)}
            onSend={async (t) => { if (await act(() => post(`/makeup-sessions/${s.id}/cancel`, { reason: t }), S.cancelled)) { setCancel(false); reload() } }} />
        </Modal>
      )}
    </div>
  )
}
