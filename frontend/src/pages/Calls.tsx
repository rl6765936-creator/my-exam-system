import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { long, short } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead, Tabs, useAct } from '../ui'
import { Editor, type Item } from './SystemSettings'

const V = T.voiceCalls

export type VoiceCallItemOut = {
  id: number; event: string; subject: string | null; slot_date: string | null; slot_time: string | null; cancelled: boolean; mine: boolean
}
export type VoiceCallOut = {
  /** send_date ו-send_time: מועד השליחה בפועל, גם כשהוא זז למוצאי שבת או חג (החלטה 1100). */
  id: number; student: string; send_date: string; send_time?: string; morning: boolean; kind: 'reminder' | 'year_end'
  status: 'planned' | 'sent' | 'failed' | 'cancelled'; error: string | null; items: VoiceCallItemOut[]; can_cancel: boolean
}

/** רשימת הצינתוקים (042): כרטיס לכל שיחה, ובו כפתור ביטול גדול לשיחה שעוד לא יצאה. */
export function CallsList({ calls, onCancel }: { calls: VoiceCallOut[]; onCancel: (c: VoiceCallOut) => void }) {
  if (!calls.length) return <Empty>{V.empty}</Empty>
  return (
    <div className="stack">
      {calls.map((c) => (
        <section key={c.id} className="card" aria-label={c.student} style={c.status === 'cancelled' ? { opacity: 0.6 } : undefined}>
          <div className="row wrap" style={{ justifyContent: 'space-between' }}>
            <div>
              <strong>{c.student}</strong>
              <div className="muted">{V.goesOut(long(c.send_date), c.send_time ? V.atTime(c.send_time) : c.morning ? V.morning : V.afternoon)}</div>
            </div>
            <span className={`tag${c.status === 'failed' ? ' mark' : ''}`}>{V.status[c.status]}</span>
          </div>
          {c.kind === 'year_end' && <div className="muted">{V.yearEnd}</div>}
          <ul>
            {c.items.map((it) => (
              <li key={it.id} style={it.cancelled ? { textDecoration: 'line-through' } : undefined}>
                {it.event}{it.slot_date && ` · ${V.slotOn(short(it.slot_date))}`}
                {it.cancelled && <span className="tag">{V.cancelledTag}</span>}
              </li>
            ))}
          </ul>
          {c.error && <div className="muted">{c.error}</div>}
          {c.can_cancel && (
            <button className="btn mark" aria-label={V.cancelFor(c.student)} onClick={() => onCancel(c)}>{V.cancel}</button>
          )}
        </section>
      ))}
    </div>
  )
}

/** FIX36 (#289, ט62): המזכירה קובעת מתי יוצא צינתוק סוף השנה. השרת מחזיר למזכירה רק את ההגדרות שהיא רשאית לשנות. */
export function YearEndSettings() {
  const { data, reload } = useApi<Item[]>('/settings')
  const items = (data ?? []).filter((x) => x.key.startsWith('voice.year_end_'))
  if (!items.length) return null
  return (
    <div className="card stack-sm" style={{ marginTop: 16 }}>
      <h2>{V.yearEndTitle}</h2>
      <div className="faint">{V.yearEndSub}</div>
      <div className="t-wrap">
        <table className="t">
          <tbody>{items.map((it) => <Editor key={it.key} it={it} onSaved={reload} />)}</tbody>
        </table>
      </div>
    </div>
  )
}

export default function Calls() {
  const act = useAct()
  const { has } = useAuth()
  const [tab, setTab] = useState<'planned' | 'recent'>('planned')
  const { data, error, reload } = useApi<VoiceCallOut[]>(`/voice-calls?status=${tab}`)
  return (
    <div>
      <PageHead title={V.title} sub={V.sub} />
      <Tabs value={tab} onChange={setTab} tabs={[['planned', V.tabs.planned], ['recent', V.tabs.recent]]} />
      {!data ? <Loading error={error} /> : (
        <CallsList calls={data} onCancel={async (c) => { if (await act(() => post(`/voice-calls/${c.id}/cancel`), V.cancelled)) reload() }} />
      )}
      {has('secretary') && <YearEndSettings />}
    </div>
  )
}
