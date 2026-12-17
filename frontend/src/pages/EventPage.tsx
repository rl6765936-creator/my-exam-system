import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, del, download, downloadFile, post, ApiError } from '../api'
import FileUpload from '../components/FileUpload'
import { type Candidate } from '../components/ParticipantsPicker'
import { useAuth } from '../auth'
import { dateTime, hebDate, long, short, todayIso } from '../dates'
import { BEFORE_PUBLISH, eventStatusTag } from '../eventStatus'
import { useApi } from '../hooks'
import { T } from '../texts'
import { EXAM_TYPES, Empty, Field, Icon, Loading, Modal, PageHead, Phone, ReasonBox, Tabs, TypeTag, useAct } from '../ui'
import { ClashPanel, FindingList, HeatPicker, type Analysis } from './EventForm'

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
  const tabs: [Tab, string][] = [['details', 'פרטים']]
  if (e.full) {
    tabs.push(['students', `תלמידות (${e.students_count})`])
    if (isExam && published) tabs.push(['attendance', 'נוכחות ותוצאות'])
    tabs.push(['files', 'קבצים, טופס השלמה והערות'])
    tabs.push(['history', 'היסטוריה'])
  } else if (has('management')) tabs.push(['files', 'הערות הנהלה'])

  return (
    <div>
      <PageHead
        title={<span className="row" style={{ gap: 12 }}>{e.title}</span>}
        sub={<span className="row wrap" style={{ gap: 8 }}>
          <TypeTag type={e.type} label={e.type_label} />
          <span className={eventStatusTag(e.status)}>{e.status_label}</span>
          {e.moved && <span className="tag"><Icon name="moved" /> הוזז</span>}
          {e.fixed && <span className="tag ink"><Icon name="lock" /> קבוע</span>}
          {e.source === 'import' && <span className="tag">יובא מהלוח</span>}
          {e.typed_by && <span className="tag">הוקלד על ידי {e.typed_by}</span>}
        </span>}
      >
        {e.can_manage && before && (
          <>
            <Link className="btn" to={`/events/${e.id}/edit`}>עריכה</Link>
            {e.status !== 'pending_approval' && <button className="btn primary" onClick={() => setModal('publish')}>לאשר ולפרסם</button>}
            <button className="btn" onClick={async () => { if (await act(() => del(`/events/${e.id}`), 'נמחק')) nav('/') }}>מחיקה</button>
          </>
        )}
        {e.can_manage && published && (
          <>
            <button className="btn" onClick={() => setModal('details')}>תיקון פרטים</button>
            {!e.fixed && e.date >= todayIso() && <button className="btn mark" onClick={() => setModal('date')}>שינוי תאריך</button>}
            <button className="btn danger" onClick={() => setModal('cancel')}>ביטול האירוע</button>
          </>
        )}
      </PageHead>

      {e.needs_attention && <div className="banner"><Icon name="exception" /> {e.needs_attention}</div>}
      <Tabs value={tab} tabs={tabs} onChange={(t) => { setTab(t); setSp({ tab: t }) }} />

      {tab === 'details' && <Details e={e} reload={reload} />}
      {tab === 'students' && <Students e={e} reload={reload} />}
      {tab === 'attendance' && <Attendance e={e} />}
      {tab === 'files' && <Files e={e} reload={reload} />}
      {tab === 'history' && <History id={e.id} />}

      {modal === 'date' && <ChangeDate e={e} onClose={() => { setModal(null); reload() }} />}
      {modal === 'cancel' && <CancelEvent e={e} onClose={() => { setModal(null); reload() }} />}
      {modal === 'details' && <EditDetails e={e} onClose={() => { setModal(null); reload() }} />}
      {modal === 'publish' && <PublishDraft e={e} onClose={() => { setModal(null); reload() }} />}
    </div>
  )
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  if (v === null || v === undefined || v === '') return null
  return (
    <div className="row top" style={{ padding: '6px 0', borderBottom: '1px solid var(--rule)' }}>
      <span style={{ width: 190, fontWeight: 600, fontSize: 16 }}>{k}</span>
      <span className="grow">{v}</span>
    </div>
  )
}

function Details({ e }: { e: any; reload: () => void }) {
  return (
    <div className="grid2" style={{ alignItems: 'start' }}>
      <div className="card">
        <Row k="תאריך" v={<>{long(e.date)} · {hebDate(e.date, true)}</>} />
        <Row k="שעה" v={<span className="num">{e.time}</span>} />
        <Row k="מקצוע" v={e.subject} />
        <Row k="קבוצה" v={e.group} />
        <Row k="מספר תלמידות" v={<span className="num">{e.students_count}</span>} />
        <Row k="ימים חסומים" v={(e.blocked_before || e.blocked_after) ? `${e.blocked_before} לפני · ${e.blocked_after} אחרי` : 'אין'} />
        <Row k="קבוע או גמיש" v={e.fixed ? 'קבוע' : 'גמיש'} />
        <Row k="מרכזת" v={<span className="row">{e.owner.name} <Phone n={e.owner.phone} /></span>} />
        {e.full && (
          <>
            <Row k="תחילת עבודה" v={e.prep_start && long(e.prep_start)} />
            <Row k="משך" v={e.duration_minutes && `${e.duration_minutes} דקות`} />
            <Row k="מורה" v={e.teacher_name} />
            <Row k="תיאור" v={e.description && <span style={{ whiteSpace: 'pre-line' }}>{e.description}</span>} />
            <Row k="הערות פנימיות" v={e.internal_notes} />
            <Row k="דחייה" v={e.postponable ? `אפשר לבקש${e.max_postpone_days ? `, עד ${e.max_postpone_days} ימי לימודים` : ''}${e.allow_advance ? ' · מותר להקדים' : ''}` : 'לא ניתן לבקש דחייה'} />
          </>
        )}
        {!e.full && <div className="faint" style={{ marginTop: 10 }}>זה אירוע של מרכזת אחרת. מוצגים פרטי התכנון בלבד.</div>}
      </div>
      {e.full && (
        <div className="stack">
          <h3>בקשות אישור</h3>
          {!e.requests?.length && <Empty>לא נשלחו בקשות על האירוע</Empty>}
          {e.requests?.map((r: any) => (
            <div key={r.id} className="card flat">
              <div className="row spread">
                <b>{{ create: 'יצירה', date: 'שינוי תאריך', cancel: 'ביטול', list: 'שינוי רשימה', chain: 'שרשרת הזזות' }[r.kind as string]}{r.new_value?.date ? ` ל-${short(r.new_value.date)}` : ''}</b>
                <span className={'tag ' + (r.status === 'approved' ? 'ok' : r.status === 'pending' ? 'mark' : 'bad')}>
                  {{ pending: 'ממתינה', approved: 'אושרה', rejected: 'נדחתה', cancelled: 'בוטלה', expired: 'פג תוקף' }[r.status as string] || r.status}
                </span>
              </div>
              {r.reason && <div className="faint">סיבה: {r.reason}</div>}
              {r.approvers.map((a: any) => (
                <div key={a.name} className="row" style={{ fontSize: 16 }}>
                  <span>{a.name}{a.substitute ? ` (מחליפה: ${a.substitute})` : ''}:</span>
                  <b>{a.decision === 'approved' ? 'אישרה' : a.decision === 'rejected' ? 'דחתה' : 'ממתינה'}</b>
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
  const [remove, setRemove] = useState<number[]>([])
  const [adding, setAdding] = useState(false)
  const [pp, setPp] = useState<number | null>(null)
  const [ppReason, setPpReason] = useState('')
  const canChange = e.can_manage && e.status === 'published'
  const active = e.participants.filter((p: any) => !p.manually_excluded)
  const send = async (add: number[], rem: number[], reason: string) => {
    const r = await act(() => post(`/events/${e.id}/participants`, { add, remove: rem, reason }))
    if (r) { setRemove([]); setAdding(false); reload() }
  }
  return (
    <div className="stack">
      {canChange && (
        <div className="row">
          <button className="btn" onClick={() => setAdding(true)}>הוספת תלמידות</button>
          {remove.length > 0 && <span className="tag mark">{remove.length} מסומנות להוצאה</span>}
        </div>
      )}
      {remove.length > 0 && (
        <ReasonBox label="סיבת השינוי (חובה)" sendText="הוצאה מהרשימה" onCancel={() => setRemove([])} onSend={(t) => send([], remove, t)} />
      )}
      <div className="t-wrap">
        <table className="t">
          <thead><tr>{canChange && <th />}<th>שם</th><th>ת"ז</th><th>כיתת אם</th><th>מצב</th>{has('secretary') && e.postponable && <th />}</tr></thead>
          <tbody>
            {e.participants.map((p: any) => (
              <tr key={p.student_id} style={p.manually_excluded ? { opacity: 0.5 } : undefined}>
                {canChange && <td>{!p.manually_excluded && <input type="checkbox" checked={remove.includes(p.student_id)} onChange={(x) => setRemove(x.target.checked ? [...remove, p.student_id] : remove.filter((i) => i !== p.student_id))} />}</td>}
                <td>{p.name}</td>
                <td className="num">{p.national_id}</td>
                <td>{p.home_class}</td>
                <td>{p.manually_excluded ? <span className="tag">{T.participants.excluded}</span> : p.pending_add ? <span className="tag mark">{T.participants.pendingAdd}</span> : p.origin === 'manual' ? <span className="tag">{T.participants.manual}</span> : ''}</td>
                {has('secretary') && e.postponable && (
                  <td>{!p.manually_excluded && <button className="btn sm ghost" onClick={() => setPp(p.student_id)}>בקשת דחייה בשמה</button>}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="faint">{active.length} משתתפות פעילות</div>
      {adding && <AddStudents e={e} onClose={() => setAdding(false)} onSend={(ids, reason) => send(ids, [], reason)} />}
      {pp && (
        <Modal title="בקשת דחייה בשם תלמידה" onClose={() => setPp(null)}>
          <div className="stack">
            <div className="note">הבקשה תסומן "הוגשה על ידי המזכירות", והתלמידה תקבל הודעה.</div>
            <Field label="עילה">
              <select value={ppReason} onChange={(x) => setPpReason(x.target.value)}>
                <option value="">בחרי</option>
                {me?.postpone_reasons.map((r) => <option key={r}>{r}</option>)}
              </select>
            </Field>
            <button className="btn primary" disabled={!ppReason} onClick={async () => {
              if (await act(() => post('/me/postpone', { event_id: e.id, student_id: pp, reason: ppReason }), 'הבקשה נשלחה למרכזת')) setPp(null)
            }}>שליחה</button>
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
    <Modal title="הוספת תלמידות לאירוע" onClose={onClose}>
      <div className="stack">
        <input type="search" placeholder="חיפוש לפי שם או ת״ז" value={q} onChange={(x) => setQ(x.target.value)} />
        <div style={{ maxHeight: 260, overflow: 'auto', columns: 2 }}>
          {shown.map((s) => (
            <label key={s.student_id} className="check" style={{ display: 'flex' }}>
              <input type="checkbox" checked={sel.includes(s.student_id)} onChange={(x) => setSel(x.target.checked ? [...sel, s.student_id] : sel.filter((i) => i !== s.student_id))} /> {s.name} <span className="faint">({s.groups.join(', ')})</span>
            </label>
          ))}
        </div>
        <div className="faint">אפשר להוסיף רק תלמידות מהקבוצות שבאחריות המרכזת. הוספה שיוצרת התנגשות תישלח לאישור.</div>
        {sel.length > 0 && <ReasonBox label={`סיבת ההוספה של ${sel.length} תלמידות (חובה)`} sendText="הוספה" onCancel={onClose} onSend={(t) => onSend(sel, t)} />}
      </div>
    </Modal>
  )
}

function Attendance({ e }: { e: any }) {
  const act = useAct()
  const { data, error, reload } = useApi<any>(`/events/${e.id}/attendance`)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<any>(null)
  if (!data) return <Loading error={error} />
  const set = async (sid: number, status: string) => {
    if (await act(() => post(`/events/${e.id}/attendance`, { student_id: sid, status }))) reload()
  }
  const doPreview = async () => {
    if (!file) return
    const fd = new FormData()
    fd.append('kind', 'attendance')
    fd.append('context', JSON.stringify({ event_id: e.id }))
    fd.append('file', file)
    setPreview(await act(() => api('/imports/preview', { form: fd })))
  }
  const L: Record<string, string> = { not_entered: 'טרם הוזן', present: 'נכחה', absent: 'נעדרה', passed: 'עברה', failed: 'לא עברה', postponed: 'נדחה באישור' }
  return (
    <div className="stack">
      <div className="row wrap">
        {Object.entries(data.counts).map(([k, v]) => <span key={k} className={'tag ' + (k === 'absent' || k === 'failed' ? 'bad' : k === 'passed' ? 'ok' : '')}>{L[k]}: <b className="num">{String(v)}</b></span>)}
        <span className="grow" />
        <span className={'tag ' + (data.list_status === 'approved' ? 'ok' : data.list_status === 'pending' ? 'mark' : '')}>
          רשימה: {{ none: 'לא הוזנה', pending: 'ממתינה לאישור', approved: 'אושרה' }[data.list_status as string]}
        </span>
        {data.can_approve && data.list_status === 'pending' && (
          <button className="btn primary" onClick={async () => { const r = await act(() => post(`/events/${e.id}/attendance/approve`)); if (r) { reload() } }}>אישור הרשימה</button>
        )}
      </div>
      {data.list_status === 'approved' && <div className="note plain">הרשימה אושרה. כל תיקון נרשם בהיסטוריה ומעדכן את החובות מיד.</div>}
      <div className="card flat row wrap">
        <b>ייבוא מקובץ:</b>
        <button className="btn sm" onClick={() => act(() => download(`/events/${e.id}/attendance/template.xlsx`, `נוכחות-${e.id}.xlsx`))}>הורדת תבנית</button>
        <input type="file" accept=".xlsx" onChange={(x) => { setFile(x.target.files?.[0] || null); setPreview(null) }} />
        <button className="btn sm" disabled={!file} onClick={doPreview}>תצוגה מקדימה</button>
      </div>
      {preview && <ImportPreview p={preview} onDone={() => { setPreview(null); setFile(null); reload() }} />}
      <div className="t-wrap">
        <table className="t">
          <thead><tr><th>שם</th><th>ת"ז</th><th>מצב</th><th>מקור</th><th>עדכון ידני</th></tr></thead>
          <tbody>
            {data.rows.map((r: any) => (
              <tr key={r.student_id}>
                <td>{r.name}</td>
                <td className="num">{r.national_id}</td>
                <td><span className={'tag ' + (['absent', 'failed'].includes(r.status) ? 'bad' : r.status === 'passed' ? 'ok' : '')}>{r.status_label}</span></td>
                <td className="faint">{{ import: 'ייבוא', manual: 'ידני', postpone: 'בקשת דחייה' }[r.source as string] || r.source || ''}</td>
                <td>
                  {r.status !== 'postponed' && (
                    <select value={r.status} onChange={(x) => set(r.student_id, x.target.value)}>
                      {['not_entered', 'present', 'absent', 'passed', 'failed'].map((s) => <option key={s} value={s}>{L[s]}</option>)}
                    </select>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

type PreviewRow = { line: number; row: Record<string, string>; reason?: string; data?: { student?: string } }

function PreviewGroup({ title, rows, tone, note }: { title: string; rows: PreviewRow[]; tone: string; note?: string }) {
  const X = T.imports
  return (
    <details className="stack-sm" open={rows.length > 0 && tone !== 'ok'}>
      <summary><span className={`tag ${tone}`}>{title}: <b className="num">{rows.length}</b></span>{note && <span className="faint"> {note}</span>}</summary>
      {!rows.length ? <div className="faint">{X.none}</div> : (
        <div className="t-wrap" style={{ maxHeight: 260 }}>
          <table className="t">
            <thead><tr><th>{X.line}</th><th>{X.content}</th><th>{tone === 'ok' ? X.student : X.reason}</th></tr></thead>
            <tbody>{rows.map((x) => (
              <tr key={x.line}><td className="num">{x.line}</td><td>{Object.values(x.row).join(' | ')}</td>
                <td>{tone === 'ok' ? (x.data?.student ?? '') : x.reason}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </details>
  )
}

/** תצוגה מקדימה גנרית לכל סוג ייבוא (משימה 010): תקינות, לא זוהו, כפולות (ושגיאות). */
export function ImportPreview({ p, onDone }: { p: any; onDone: (result?: any) => void }) {
  const act = useAct()
  const X = T.imports
  const canCommit = p.can_commit !== false
  return (
    <div className="card stack">
      <h3>{X.title(p.title)}</h3>
      {p.already_imported && <div className="note bad">{X.already(dateTime(p.already_imported_at))}</div>}
      {!canCommit && <div className="note">{X.previewOnly}</div>}
      <PreviewGroup title={X.ok} rows={p.ok} tone="ok" />
      <PreviewGroup title={X.unknown} rows={p.unknown} tone="mark" note={canCommit ? X.unknownNote : undefined} />
      <PreviewGroup title={X.duplicates} rows={p.duplicates} tone="" />
      {p.errors.length > 0 && <PreviewGroup title={X.errors} rows={p.errors} tone="bad" />}
      <div className="row">
        {canCommit && <button className="btn primary" disabled={!p.ok.length && !p.unknown.length} onClick={async () => {
          const r = await act(() => post(`/imports/${p.import_id}/commit`), X.saved)
          if (r) onDone(r)
        }}>{X.save}</button>}
        <button className="btn ghost" onClick={() => onDone()}>{canCommit ? X.cancel : X.close}</button>
      </div>
    </div>
  )
}

function Files({ e, reload }: { e: any; reload: () => void }) {
  const { has } = useAuth()
  const act = useAct()
  const form = useApi<any>(EXAM_TYPES.includes(e.type) && e.full ? `/events/${e.id}/makeup-form` : null)
  const [note, setNote] = useState('')
  return (
    <div className="grid2" style={{ alignItems: 'start' }}>
      {e.full && (
        <div className="stack">
          <div className="card">
            <h3>קבצים מצורפים</h3>
            {!e.files.length && <div className="faint">אין קבצים</div>}
            {e.files.map((f: any) => (
              <div key={f.id}><button className="btn ghost" onClick={() => act(() => downloadFile(f.id))}><Icon name="file" /> {f.name}</button></div>
            ))}
            {e.can_manage && <div style={{ marginTop: 10 }}><FileUpload path={`/events/${e.id}/files`} onUploaded={reload} /></div>}
          </div>
          {EXAM_TYPES.includes(e.type) && (
            <div className="card">
              <h3>טופס מבחן להשלמה</h3>
              <p className="faint" style={{ marginTop: 0 }}>הטופס נכנס לערכת המבחן של מועדי ההשלמה.</p>
              {form.data ? (
                <div className="row"><button className="btn ghost" onClick={() => act(() => downloadFile(form.data.file.id))}><Icon name="file" /> {form.data.file.name}</button><span className="faint">הועלה {dateTime(form.data.uploaded_at)}</span></div>
              ) : <div className="note">עדיין לא הועלה טופס</div>}
              {has('coordinator', 'secretary') && <div style={{ marginTop: 10 }}><FileUpload path={`/events/${e.id}/makeup-form`} extensions={['.pdf', '.docx']} onUploaded={form.reload} /></div>}
            </div>
          )}
        </div>
      )}
      <div className="card stack-sm">
        <h3>הערות הנהלה</h3>
        {!e.notes?.length && <div className="faint">אין הערות</div>}
        {e.notes?.map((n: any, i: number) => (
          <div key={i} className="note plain"><b>{n.author}</b> · <span className="faint">{dateTime(n.created_at)}</span><div>{n.text}</div></div>
        ))}
        {has('management') && (
          <div className="stack-sm">
            <textarea placeholder="הערה למרכזת (תגיע אליה בסיכום היומי, התלמידות לא רואות)" value={note} onChange={(x) => setNote(x.target.value)} />
            <button className="btn primary" disabled={!note.trim()} onClick={async () => { if (await act(() => post(`/events/${e.id}/notes`, { text: note }), 'ההערה נשמרה')) { setNote(''); reload() } }}>שמירת הערה</button>
          </div>
        )}
      </div>
    </div>
  )
}

export function History({ id, path }: { id: number; path?: string }) {
  const { data, error } = useApi<any[]>(path || `/events/${id}/history`)
  if (!data) return <Loading error={error} />
  const fmt = (o: any) => o ? Object.entries(o).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ') : ''
  return (
    <div className="t-wrap">
      <table className="t">
        <thead><tr><th>מתי</th><th>פעולה</th><th>מי</th><th>לפני</th><th>אחרי</th><th>סיבה</th></tr></thead>
        <tbody>
          {data.map((h) => (
            <tr key={h.id}>
              <td className="num" style={{ whiteSpace: 'nowrap' }}>{dateTime(h.at)}</td>
              <td>{h.action}</td>
              <td>{h.actor}{h.typed_by ? <div className="faint">הוקלד: {h.typed_by}</div> : null}{h.approver ? <div className="faint">אישרה: {h.approver}</div> : null}</td>
              <td className="faint">{fmt(h.old)}</td>
              <td className="faint">{fmt(h.new)}</td>
              <td>{h.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ChangeDate({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const [d, setD] = useState('')
  const [reason, setReason] = useState('')
  const [urgent, setUrgent] = useState(false)
  const [pv, setPv] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    setPv(null)
    if (!d) return
    post(`/events/${e.id}/change-date/preview`, { date: d }).then(setPv).catch((x: ApiError) => setPv({ rule_error: x.message, findings: [] }))
  }, [d, e.id])
  const send = async (send_request: boolean) => {
    setBusy(true)
    const r = await act(() => post(`/events/${e.id}/change-date`, { date: d, reason, send_request, urgent }))
    setBusy(false)
    if (r?.saved) onClose()
  }
  const sendChain = async (c: any) => {
    if (await act(() => post(`/events/${e.id}/chain`, { steps: c.steps, reason, urgent }), 'נשלחה בקשה לשרשרת ההזזות')) onClose()
  }
  return (
    <Modal title={`שינוי תאריך: ${e.title}`} onClose={onClose} wide>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 340px', gap: 20 }}>
        <div className="stack">
          <div className="form-grid">
            <Field label="תאריך נוכחי"><input type="text" value={long(e.date)} disabled /></Field>
            <Field label="תאריך חדש"><input type="date" value={d} onChange={(x) => setD(x.target.value)} /></Field>
            <Field label="סיבה (חובה)" className="full"><textarea value={reason} onChange={(x) => setReason(x.target.value)} style={{ minHeight: 60 }} /></Field>
          </div>
          {pv?.rule_error && <div className="note bad">{pv.rule_error}</div>}
          {pv && !pv.rule_error && (
            <>
              <div className="note plain">
                ההזזה תשפיע על <b className="num">{pv.students}</b> תלמידות, שיקבלו הודעה.
                {pv.adjacent?.length > 0 && <div style={{ marginTop: 6 }}>מרכזות עם מבחנים צמודים שיקבלו עדכון: {pv.adjacent.map((a: any) => `${a.coordinator} (${a.event}, ${short(a.date)}, ${a.common} משותפות)`).join(' · ')}</div>}
              </div>
              {pv.findings.length > 0 && <FindingList findings={pv.findings} />}
              {pv.alternatives?.length > 0 && (
                <div className="row wrap"><b>חלופות פנויות:</b>{pv.alternatives.map((a: any) => <button key={a.date} className="btn sm" onClick={() => setD(a.date)}>{short(a.date)}</button>)}</div>
              )}
              {pv.chains?.length > 0 && (
                <div className="stack-sm">
                  <b>אפשר גם בשרשרת הזזות:</b>
                  {pv.chains.map((c: any, i: number) => (
                    <div key={i} className="card flat">
                      {c.steps.map((s: any) => <div key={s.event_id}>{s.title} ({s.coordinator}): {short(s.from)} ← {short(s.to)}</div>)}
                      <div className="row" style={{ marginTop: 6 }}>
                        <span className="faint">{c.students} תלמידות · מאשרות: {c.coordinators.join(', ')}</span>
                        <button className="btn sm" disabled={!reason.trim()} onClick={() => sendChain(c)}>שליחת השרשרת לאישור</button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="row">
                {pv.has_clash ? (
                  <>
                    <button className="btn primary" disabled={busy || !reason.trim()} onClick={() => send(true)}>שליחת בקשה ל{pv.needs_approval_from.join(' ול')}</button>
                    <label className="check"><input type="checkbox" checked={urgent} onChange={(x) => setUrgent(x.target.checked)} /> דחוף</label>
                  </>
                ) : (
                  <button className="btn primary" disabled={busy || !reason.trim()} onClick={() => send(false)}>שמירת התאריך החדש</button>
                )}
              </div>
            </>
          )}
        </div>
        <HeatPicker group={`${e.group_type}:${e.group_id ?? ''}`} value={d} onPick={setD} eventId={e.id} />
      </div>
    </Modal>
  )
}

function CancelEvent({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const { data } = useApi<any>(`/events/${e.id}/cancel/preview`)
  return (
    <Modal title={`ביטול: ${e.title}`} onClose={onClose}>
      <div className="stack">
        {data && (
          <div className="note">
            <b className="num">{data.students}</b> תלמידות יקבלו הודעה על הביטול.
            {data.adjacent?.length > 0 && <div>מרכזות עם מבחנים צמודים: {data.adjacent.map((a: any) => `${a.coordinator} (${a.event})`).join(', ')}</div>}
          </div>
        )}
        <ReasonBox label="סיבת הביטול (חובה)" danger sendText="ביטול האירוע" onCancel={onClose}
          onSend={async (t) => { if (await act(() => post(`/events/${e.id}/cancel`, { reason: t }), 'האירוע בוטל')) onClose() }} />
      </div>
    </Modal>
  )
}

function EditDetails({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const [f, setF] = useState({ title: e.title, description: e.description || '', duration_minutes: e.duration_minutes || '', teacher_name: e.teacher_name || '', internal_notes: e.internal_notes || '', time: e.time })
  const [notifyS, setNotify] = useState(true)
  return (
    <Modal title="תיקון פרטים" onClose={onClose}>
      <div className="stack">
        <div className="faint">אחרי הפרסום אפשר לתקן פרטים ושעה באותו יום. לשינוי תאריך יש מסלול נפרד.</div>
        <div className="form-grid">
          <Field label="שם" className="full"><input type="text" value={f.title} onChange={(x) => setF({ ...f, title: x.target.value })} /></Field>
          <Field label="שעה"><input type="time" value={f.time} onChange={(x) => setF({ ...f, time: x.target.value })} /></Field>
          <Field label="משך (דקות)"><input type="number" value={f.duration_minutes} onChange={(x) => setF({ ...f, duration_minutes: x.target.value })} /></Field>
          <Field label="מורה"><input type="text" value={f.teacher_name} onChange={(x) => setF({ ...f, teacher_name: x.target.value })} /></Field>
          <Field label="תיאור" className="full"><textarea value={f.description} onChange={(x) => setF({ ...f, description: x.target.value })} /></Field>
          <Field label="הערות פנימיות" className="full"><textarea value={f.internal_notes} onChange={(x) => setF({ ...f, internal_notes: x.target.value })} /></Field>
        </div>
        <label className="check"><input type="checkbox" checked={notifyS} onChange={(x) => setNotify(x.target.checked)} /> לשלוח עדכון לתלמידות</label>
        <button className="btn primary" onClick={async () => {
          if (await act(() => api(`/events/${e.id}/details`, { method: 'PATCH', body: { ...f, duration_minutes: f.duration_minutes ? Number(f.duration_minutes) : null, notify_students: notifyS } }), 'נשמר')) onClose()
        }}>שמירה</button>
      </div>
    </Modal>
  )
}

function PublishDraft({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const [a, setA] = useState<Analysis | null>(null)
  const [urgent, setUrgent] = useState(false)
  const run = async (extra: any = {}) => {
    const r = await act(() => post(`/events/${e.id}/publish`, extra))
    if (!r) return
    if (r.saved) onClose()
    else setA(r)
  }
  useEffect(() => { run() }, []) // eslint-disable-line
  return (
    <Modal title="לאשר ולפרסם" onClose={onClose}>
      {!a ? <div className="empty">בודקת מול הלוח…</div> : (
        <ClashPanel a={a} urgent={urgent} setUrgent={setUrgent} busy={false} onPick={() => {}}
          onSend={() => run({ send_request: true, urgent })} onConfirmLoad={() => run({ confirm_load: true })} onBack={onClose} />
      )}
    </Modal>
  )
}
