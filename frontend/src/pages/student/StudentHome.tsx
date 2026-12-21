import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useAuth } from '../../auth'
import { todayIso } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, Loading, Modal } from '../../ui'
import type { BoardData, BoardItem } from './board'
import { PostponeBox, type PostponeState } from './PostponeBox'
import { EventDetails, Legend, NotFinal, StudentCalendar, UpcomingStrip } from './StudentBoard'
import UpdatesPopup from './UpdatesPopup'

const B = T.student.board

export default function StudentHome() {
  const { me } = useAuth()
  const [sp, setSp] = useSearchParams()
  const { data, error, reload } = useApi<BoardData>('/me/events')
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
    <div className="stack d-board">
      <UpdatesPopup />
      <div className="d-board-head">
        <div>
          <h1 className="d-h1">{B.hello(me?.full_name.split(' ')[0] ?? '')}</h1>
          <div className="d-board-sub">{data.student.home_class} · {data.student.specializations.join(' · ')}{newCount ? <> · <span className="hl">{B.newCount(newCount)}</span></> : null}</div>
        </div>
        <Link to="/me/makeups" className="d-btn d-btn-yellow">{B.makeupsLink}</Link>
      </div>
      {Array.isArray(messages) && messages.length > 0 && <SubjectMessages items={messages} />}
      <UpcomingStrip items={data.items} today={t} onOpen={open} />
      <div className="d-board-foot">
        <Legend />
        <NotFinal />
      </div>
      <StudentCalendar items={data.items} tabs={data.tabs} year={data.year} today={t} student={data.student} onOpen={open} footer={false} />
      {/* אזור החובות: התוכן נבנה במשימה 028 (#29) */}
      <section className="stack-sm" aria-labelledby="my-debts">
        <h2 id="my-debts" className="d-h2">{T.student.debtsTitle}</h2>
        <Empty>{T.student.debtsEmpty}</Empty>
      </section>
      {/* פתיחת האירוע מסמנת בשרת שהתלמידה ראתה אותו, ולכן בסגירה טוענים את הלוח מחדש: התגית "חדש" והמונה מתעדכנים (FIX39) */}
      {openId && <EventModal id={Number(openId)} onClose={() => { setSp({}); void reload() }} />}
      {local && <Modal title={local.title} onClose={() => setLocal(null)}><EventDetails e={local} /></Modal>}
    </div>
  )
}

type SubjectMessage = { coordinator: string; subjects: string[]; message: string }

function SubjectMessages({ items }: { items: SubjectMessage[] }) {
  return (
    <section className="d-card d-msgs" aria-labelledby="subject-messages">
      <h2 id="subject-messages" className="d-tag d-tag-blue">{T.subjectMessages.title}</h2>
      <div className="d-msgs-list">
        {items.map((m) => (
          <div key={m.coordinator} className="d-msg">
            <span className="d-msg-from">{T.subjectMessages.from(m.coordinator, m.subjects)}:</span> <span style={{ whiteSpace: 'pre-line' }}>{m.message}</span>
          </div>
        ))}
      </div>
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
