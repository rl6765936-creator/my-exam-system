import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, post } from '../../api'
import { useAuth } from '../../auth'
import { todayIso } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Loading, Modal } from '../../ui'
import type { BoardData, BoardItem } from './board'
import { PostponeBox, type PostponeState } from './PostponeBox'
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
  const { data: e, error, reload } = useApi<BoardItem & { postpone?: PostponeState | null }>(`/me/events/${id}`)
  return (
    <Modal title={e ? e.title : B.loadingTitle} onClose={onClose}>
      {!e ? <Loading error={error} /> : (
        <div className="stack">
          <EventDetails e={e} />
          {e.postpone && <PostponeBox eventId={Number(e.id)} state={e.postpone} reasons={me?.postpone_reasons ?? []} reload={reload} />}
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
