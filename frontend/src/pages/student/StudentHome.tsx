import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, post } from '../../api'
import { useAuth } from '../../auth'
import { todayIso } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Field, Loading, Modal, useAct } from '../../ui'
import type { BoardData, BoardItem } from './board'
import { EventDetails, StudentCalendar, UpcomingStrip } from './StudentBoard'

const B = T.student.board

export default function StudentHome() {
  const { me } = useAuth()
  const [sp, setSp] = useSearchParams()
  const { data, error } = useApi<BoardData>('/me/events')
  // המסרים הקבועים של מרכזות המקצועות שלה (U2). נטען יחד עם הלוח, ובלי מסרים לא מוצג כלום
  const { data: messages } = useApi<SubjectMessage[]>('/me/subject-messages')
  const [local, setLocal] = useState<BoardItem | null>(null)
  const openId = sp.get('event')
  if (!data) return <Loading error={error} />

  const t = todayIso()
  // אירוע נפתח לפי הכתובת (גם מקישור בהתראה); חג ומועד השלמה – מהנתונים שכבר בלוח
  const open = (it: BoardItem) => (it.kind === 'event' ? setSp({ event: String(it.id) }) : setLocal(it))
  const newCount = data.items.filter((i) => i.is_new).length

  return (
    <div className="stack">
      <UpdatesPopup />
      <div className="row spread">
        <div>
          <h1>{B.hello(me?.full_name.split(' ')[0] ?? '')}</h1>
          <div className="muted">{data.student.home_class} · {data.student.specializations.join(' · ')}{newCount ? <> · <span className="hl">{B.newCount(newCount)}</span></> : null}</div>
        </div>
        <Link to="/me/makeups" className="btn mark">{B.makeupsLink}</Link>
      </div>
      {Array.isArray(messages) && messages.length > 0 && <SubjectMessages items={messages} />}
      <UpcomingStrip items={data.items} today={t} onOpen={open} />
      <StudentCalendar items={data.items} tabs={data.tabs} year={data.year} today={t} onOpen={open} />
      {/* אזור החובות: התוכן נבנה במשימה 028 (#29) */}
      <section className="stack-sm" aria-labelledby="my-debts">
        <h2 id="my-debts">{T.student.debtsTitle}</h2>
        <Empty>{T.student.debtsEmpty}</Empty>
      </section>
      {openId && <EventModal id={Number(openId)} onClose={() => setSp({})} />}
      {local && <Modal title={local.title} onClose={() => setLocal(null)}><EventDetails e={local} /></Modal>}
    </div>
  )
}

type SubjectMessage = { coordinator: string; subjects: string[]; message: string }

function SubjectMessages({ items }: { items: SubjectMessage[] }) {
  return (
    <section className="card stack-sm" aria-labelledby="subject-messages">
      <h2 id="subject-messages">{T.subjectMessages.title}</h2>
      {items.map((m) => (
        <div key={m.coordinator}>
          <div className="faint">{T.subjectMessages.from(m.coordinator, m.subjects)}</div>
          <div style={{ whiteSpace: 'pre-line' }}>{m.message}</div>
        </div>
      ))}
    </section>
  )
}

function EventModal({ id, onClose }: { id: number; onClose: () => void }) {
  const { me } = useAuth()
  const act = useAct()
  const { data: e, error, reload } = useApi<BoardItem & { postpone?: any }>(`/me/events/${id}`)
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const L: Record<string, string> = { pending: 'הבקשה ממתינה לתשובת המרכזת', approved: 'הבקשה אושרה', rejected: 'הבקשה נדחתה', cancelled: 'הבקשה בוטלה' }
  return (
    <Modal title={e ? e.title : B.loadingTitle} onClose={onClose}>
      {!e ? <Loading error={error} /> : (
        <div className="stack">
          <EventDetails e={e} />
          {e.postpone && (
            <div style={{ borderTop: '2px solid var(--ink)', paddingTop: 12 }}>
              {e.postpone.request && e.postpone.request.status !== 'cancelled' ? (
                <div className={'note ' + (e.postpone.request.status === 'approved' ? 'ok' : e.postpone.request.status === 'rejected' ? 'bad' : '')}>
                  <b>{L[e.postpone.request.status]}</b> (עילה: {e.postpone.request.reason})
                  {e.postpone.request.decision_note && <div>{e.postpone.request.decision_note}</div>}
                  {e.postpone.request.status === 'pending' && (
                    <div style={{ marginTop: 6 }}>
                      <div>עד שתתקבל תשובה, המבחן מתקיים במועדו.</div>
                      <button className="btn sm" style={{ marginTop: 6 }} onClick={async () => { if (await act(() => post(`/me/postpone/${e.postpone.request.id}/cancel`), 'הבקשה בוטלה')) reload() }}>ביטול הבקשה</button>
                    </div>
                  )}
                </div>
              ) : e.postpone.show_button && (
                !asking ? (
                  <>
                    <button className="btn mark" disabled={!e.postpone.can_submit} onClick={() => setAsking(true)}>בקשת דחייה</button>
                    {e.postpone.deadline_passed && <div className="faint">אפשר לבקש דחייה עד יום לפני המבחן</div>}
                  </>
                ) : (
                  <div className="stack-sm">
                    <Field label="עילה">
                      <select value={reason} onChange={(x) => setReason(x.target.value)}>
                        <option value="">בחרי</option>
                        {me?.postpone_reasons.map((r) => <option key={r}>{r}</option>)}
                      </select>
                    </Field>
                    {reason === 'אחר' && <Field label="פירוט"><textarea value={text} onChange={(x) => setText(x.target.value)} /></Field>}
                    <div className="row">
                      <button className="btn primary" disabled={!reason || (reason === 'אחר' && !text.trim())} onClick={async () => {
                        const r = await act(() => post('/me/postpone', { event_id: e.id, reason, reason_text: text || null }))
                        if (r) { setAsking(false); setMsg(r.message); reload() }
                      }}>שליחה</button>
                      <button className="btn ghost" onClick={() => setAsking(false)}>ביטול</button>
                    </div>
                  </div>
                )
              )}
              {msg && <div className="note" style={{ marginTop: 8 }}>{msg}</div>}
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}

/** חלונית עדכונים בכניסה: מה השתנה מאז הפעם הקודמת. */
function UpdatesPopup() {
  const [items, setItems] = useState<any[] | null>(null)
  useEffect(() => {
    if (sessionStorage.getItem('updates_seen')) return
    api('/notifications').then((r) => {
      const unread = r.items.filter((n: any) => !n.read)
      if (unread.length) setItems(unread)
    })
  }, [])
  if (!items) return null
  const close = () => { sessionStorage.setItem('updates_seen', '1'); setItems(null) }
  return (
    <Modal title={`${items.length} עדכונים חדשים`} onClose={close}>
      <div className="stack-sm">
        {items.slice(0, 12).map((n) => (
          <div key={n.id} className="note plain"><b>{n.title}</b>{n.body && <div className="faint" style={{ whiteSpace: 'pre-line' }}>{n.body}</div>}</div>
        ))}
        <div className="row">
          <button className="btn primary" onClick={async () => { await post('/notifications/read-all'); close() }}>קיבלתי</button>
          <span className="faint">סגירה ב-X תציג את העדכונים שוב בכניסה הבאה</span>
        </div>
      </div>
    </Modal>
  )
}
