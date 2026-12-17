import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { download, post, put } from '../api'
import { useAuth } from '../auth'
import { dateTime, long, short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Field, Icon, Loading, Modal, PageHead, ReasonBox, Seg, useAct } from '../ui'
import { ImportPreview } from '../components/ImportPreview'
import { api } from '../api'
import { maskNationalId } from '../nationalId'

export function Slots() {
  const { has } = useAuth()
  const [past, setPast] = useState(false)
  const { data, error, reload } = useApi<any[]>(`/slots?include_past=${past}`)
  const [creating, setCreating] = useState(false)
  return (
    <div>
      <PageHead title="מועדי השלמה" sub="כל מועד מיועד למקצועות או למבחנים מסוימים. תלמידה בוחרת רק מועד שמתאים לחוב שלה">
        <Seg value={past ? 'all' : 'near'} onChange={(v) => setPast(v === 'all')} options={[['near', 'קרובים'], ['all', 'הכול']]} />
        {has('secretary') && <button className="btn primary" onClick={() => setCreating(true)}><Icon name="plus" /> מועד חדש</button>}
      </PageHead>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין מועדים</Empty> : (
        <div className="grid3">
          {data.map((s) => (
            <Link key={s.id} to={`/slots/${s.id}`} className="card" style={{ textDecoration: 'none', color: 'inherit', opacity: s.status === 'cancelled' ? 0.5 : 1 }}>
              <div className="row spread">
                <h3>{long(s.date)}</h3>
                <span className="num" style={{ fontSize: 22 }}>{s.time}</span>
              </div>
              <div className="row wrap" style={{ margin: '8px 0', gap: 6 }}>
                {s.subjects.map((x: any) => <span key={x.id} className="tag">{x.name}</span>)}
                {s.events.map((x: any) => <span key={x.id} className="tag dashed">{x.title}</span>)}
              </div>
              <div className="row spread">
                <span className={'tag ' + (s.status === 'cancelled' ? 'bad' : s.status === 'held' ? 'mark' : 'ok')}>{s.status_label}</span>
                <span><b className="num">{s.count}</b> משובצות{s.pending ? <> · <b className="num">{s.pending}</b> ממתינות</> : null}</span>
              </div>
            </Link>
          ))}
        </div>
      )}
      {creating && <SlotForm onClose={() => { setCreating(false); reload() }} />}
    </div>
  )
}

function SlotForm({ slot, onClose }: { slot?: any; onClose: () => void }) {
  const act = useAct()
  const base = useApi<any>('/basedata')
  const [date, setDate] = useState(slot?.date || '')
  const [time, setTime] = useState(slot?.time || '14:30')
  const [subs, setSubs] = useState<number[]>(slot?.subjects.map((s: any) => s.id) || [])
  const [reason, setReason] = useState('')
  const save = async () => {
    const body = { date, time, subject_ids: subs, event_ids: slot?.events.map((e: any) => e.id) || [], reason }
    if (await act(() => (slot ? put(`/slots/${slot.id}`, body) : post('/slots', body)), slot ? 'המועד עודכן והנבחנות קיבלו הודעה' : 'המועד פורסם')) onClose()
  }
  return (
    <Modal title={slot ? 'שינוי מועד השלמה' : 'מועד השלמה חדש'} onClose={onClose}>
      <div className="stack">
        <div className="form-grid">
          <Field label="תאריך"><input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></Field>
          <Field label="שעה"><input type="time" value={time} onChange={(e) => setTime(e.target.value)} /></Field>
        </div>
        <Field label="מקצועות">
          <div style={{ columns: 2 }}>
            {base.data?.subjects.map((s: any) => (
              <label key={s.id} className="check" style={{ display: 'flex' }}>
                <input type="checkbox" checked={subs.includes(s.id)} onChange={(e) => setSubs(e.target.checked ? [...subs, s.id] : subs.filter((x) => x !== s.id))} /> {s.name}
              </label>
            ))}
          </div>
        </Field>
        {slot && <Field label="נימוק לשינוי (חובה)"><textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>}
        <button className="btn primary" disabled={!date || !subs.length || (slot && !reason.trim())} onClick={save}>{slot ? 'שמירה ושליחת הודעות' : 'פרסום המועד'}</button>
      </div>
    </Modal>
  )
}

export function SlotPage() {
  const { id } = useParams()
  const { has } = useAuth()
  const act = useAct()
  const { data: s, error, reload } = useApi<any>(`/slots/${id}`)
  const [edit, setEdit] = useState(false)
  const [cancel, setCancel] = useState(false)
  const [comment, setComment] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<any>(null)
  if (!s) return <Loading error={error} />
  const result = async (request_id: number, result: string) => {
    const r = await act(() => post(`/slots/${s.id}/results`, { request_id, result }), 'נשמר')
    if (r) reload()
  }
  const importResults = async () => {
    if (!file) return
    const fd = new FormData()
    fd.append('kind', 'makeup_results'); fd.append('context', JSON.stringify({ slot_id: s.id })); fd.append('file', file)
    setPreview(await act(() => api('/imports/preview', { form: fd })))
  }
  const sec = has('secretary')
  return (
    <div>
      <PageHead title={`מועד השלמה · ${long(s.date)} · ${s.time}`} sub={<span className="row wrap" style={{ gap: 6 }}>
        <span className="tag">{s.status_label}</span>
        {s.subjects.map((x: any) => <span key={x.id} className="tag">{x.name}</span>)}
        {s.reason && <span className="faint">נימוק אחרון: {s.reason}</span>}
      </span>}>
        <button className="btn" onClick={() => act(() => download(`/slots/${s.id}/kit.pdf`, `ערכת-מבחן-${s.date}.pdf`))}><Icon name="print" /> ערכת מבחן (PDF)</button>
        <button className="btn" onClick={() => act(() => download(`/slots/${s.id}/examinees.xlsx`, `נבחנות-${s.date}.xlsx`))}>רשימת נבחנות (Excel)</button>
        {sec && s.status !== 'cancelled' && <button className="btn" onClick={() => setEdit(true)}>שינוי</button>}
        {sec && s.status !== 'cancelled' && <button className="btn danger" onClick={() => setCancel(true)}>ביטול המועד</button>}
      </PageHead>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 340px', gap: 22, alignItems: 'start' }}>
        <div className="stack">
          {!s.examinees.length ? <Empty>אין נבחנות במועד הזה</Empty> : (
            <div className="t-wrap">
              <table className="t">
                <thead><tr><th>נבחנת</th><th>מבחן</th><th>מורה</th><th>טופס</th><th>מצב</th>{sec && <th>תוצאה</th>}</tr></thead>
                <tbody>
                  {s.examinees.map((x: any) => (
                    <tr key={x.request_id}>
                      <td>{x.student}<div className="faint num">{maskNationalId(x.national_id)}</div></td>
                      <td><Link to={`/events/${x.event_id}`}>{x.event}</Link></td>
                      <td>{x.teacher}</td>
                      <td>{x.has_form ? <span className="tag ok">יש</span> : <span className="tag bad">חסר</span>}</td>
                      <td>{x.status_label}{x.result_note && <div className="faint">{x.result_note}</div>}</td>
                      {sec && (
                        <td style={{ whiteSpace: 'nowrap' }}>
                          {x.status === 'assigned' && (
                            <>
                              <button className="btn sm" onClick={() => result(x.request_id, 'passed')}>עברה</button>{' '}
                              <button className="btn sm" onClick={() => result(x.request_id, 'failed')}>לא עברה</button>{' '}
                              <button className="btn sm" onClick={() => result(x.request_id, 'no_show')}>לא הגיעה</button>
                            </>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {sec && (
            <div className="card flat row wrap">
              <b>תוצאות מקובץ:</b>
              <button className="btn sm" onClick={() => act(() => download(`/slots/${s.id}/results-template.xlsx`, `תוצאות-${s.date}.xlsx`))}>תבנית</button>
              <input type="file" accept=".xlsx" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <button className="btn sm" disabled={!file} onClick={importResults}>תצוגה מקדימה</button>
            </div>
          )}
          {preview && <ImportPreview p={preview} onDone={() => { setPreview(null); reload() }} />}
        </div>
        <div className="card stack-sm">
          <h3>הערות על המועד</h3>
          {!s.comments.length && <div className="faint">אין הערות</div>}
          {s.comments.map((c: any, i: number) => <div key={i} className="note plain"><b>{c.user}</b> <span className="faint">{dateTime(c.at)}</span><div>{c.text}</div></div>)}
          {has('coordinator', 'secretary') && (
            <>
              <textarea placeholder="הערה (למשל: צריך חדר שקט)" value={comment} onChange={(e) => setComment(e.target.value)} />
              <button className="btn sm primary" disabled={!comment.trim()} onClick={async () => { if (await act(() => post(`/slots/${s.id}/comments`, { text: comment }))) { setComment(''); reload() } }}>הוספה</button>
            </>
          )}
        </div>
      </div>
      {edit && <SlotForm slot={s} onClose={() => { setEdit(false); reload() }} />}
      {cancel && (
        <Modal title="ביטול מועד השלמה" onClose={() => setCancel(false)}>
          <div className="note">המשובצות יחזרו למצב "אפשר לבחור מועד" ויקבלו הודעה.</div>
          <ReasonBox label="נימוק (חובה)" danger sendText="ביטול המועד" onCancel={() => setCancel(false)}
            onSend={async (t) => { if (await act(() => post(`/slots/${s.id}/cancel`, { reason: t }), 'המועד בוטל')) { setCancel(false); reload() } }} />
        </Modal>
      )}
    </div>
  )
}
