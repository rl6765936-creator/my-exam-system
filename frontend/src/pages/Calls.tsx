import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { long, short } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Chip, StaffEmpty, StaffHead, StaffPager, StatTiles, usePaged, type Tone } from '../components/StaffUI'
import { Loading, useAct } from '../ui'
import { Editor, type Item } from './SystemSettings'
import '../design-staff-secretary.css'

const V = T.voiceCalls
const S = T.staffSecretary.calls

export type VoiceCallItemOut = {
  id: number; event: string; subject: string | null; slot_date: string | null; slot_time: string | null; cancelled: boolean; mine: boolean
}
export type VoiceCallOut = {
  /** send_date ו-send_time: מועד השליחה בפועל, גם כשהוא זז למוצאי שבת או חג (החלטה 1100). */
  id: number; student: string; send_date: string; send_time?: string; morning: boolean; kind: 'reminder' | 'year_end'
  status: 'planned' | 'sent' | 'failed' | 'cancelled'; error: string | null; items: VoiceCallItemOut[]; can_cancel: boolean
}

/** רשימת הצינתוקים (042): שורה לכל שיחה, ובה כפתור ביטול לשיחה שעוד לא יצאה. STAFF-secretary: טבלה קומפקטית */
const statusTone = (s: VoiceCallOut['status']): Tone => (s === 'sent' ? 'green' : s === 'failed' ? 'red' : s === 'planned' ? 'yellow' : 'gray')

export function CallsList({ calls, onCancel }: { calls: VoiceCallOut[]; onCancel: (c: VoiceCallOut) => void }) {
  const { pageItems, pager } = usePaged(calls)
  if (!calls.length) return <div className="st-card sx-empty-card"><StaffEmpty title={V.empty} /></div>
  return (
    <>
    <table className="st-table sx-calls" aria-label={S.listLabel}>
      <thead>
        <tr><th>{S.colStudent}</th><th>{S.colWhen}</th><th>{S.colExams}</th><th>{S.colStatus}</th><th /></tr>
      </thead>
      <tbody>
        {pageItems.map((c) => (
          <tr key={c.id} className={c.status === 'cancelled' ? 'dimmed sx-dim' : c.status === 'failed' ? 'st-hot' : undefined}>
            <td><strong>{c.student}</strong></td>
            <td>
              {V.goesOut(long(c.send_date), c.send_time ? V.atTime(c.send_time) : c.morning ? V.morning : V.afternoon)}
              {c.kind === 'year_end' && <small className="sx-cell-sub">{V.yearEnd}</small>}
            </td>
            <td>
              <ul className="sx-call-items">
                {c.items.map((it) => (
                  <li key={it.id} className={it.cancelled ? 'sx-struck' : undefined}>
                    {it.event}{it.slot_date && ` · ${V.slotOn(short(it.slot_date))}`}
                    {it.cancelled && <> <Chip tone="gray">{V.cancelledTag}</Chip></>}
                  </li>
                ))}
              </ul>
              {c.error && <small className="sx-cell-sub">{c.error}</small>}
            </td>
            <td><Chip tone={statusTone(c.status)}>{V.status[c.status]}</Chip></td>
            <td className="st-cell-actions">
              {c.can_cancel && (
                <button type="button" className="st-btn st-btn-sm" aria-label={V.cancelFor(c.student)} onClick={() => onCancel(c)}>{V.cancel}</button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
    <StaffPager {...pager} />
    </>
  )
}

/** FIX36 (#289, ט62): המזכירה קובעת מתי יוצא צינתוק סוף השנה. השרת מחזיר למזכירה רק את ההגדרות שהיא רשאית לשנות. */
export function YearEndSettings() {
  const { data, reload } = useApi<Item[]>('/settings')
  const items = (data ?? []).filter((x) => x.key.startsWith('voice.year_end_'))
  if (!items.length) return null
  return (
    <section className="st-card sx-year-end">
      <h2 className="st-section-h">{V.yearEndTitle}</h2>
      <p className="st-sub">{V.yearEndSub}</p>
      <div className="t-wrap">
        <table className="t">
          <tbody>{items.map((it) => <Editor key={it.key} it={it} onSaved={reload} />)}</tbody>
        </table>
      </div>
    </section>
  )
}

export default function Calls() {
  const act = useAct()
  const { has } = useAuth()
  const [tab, setTab] = useState<'planned' | 'recent'>('planned')
  const { data, error, reload } = useApi<VoiceCallOut[]>(`/voice-calls?status=${tab}`)
  const count = (st: VoiceCallOut['status']) => (data ?? []).filter((c) => c.status === st).length
  const total = Math.max(1, data?.length ?? 0)
  const tile = (st: VoiceCallOut['status'], color: string) => ({ key: st, value: count(st), label: S.tiles[st], pct: (count(st) / total) * 100, color })
  const filterBtn = (k: 'planned' | 'recent', label: string) => (
    <button key={k} type="button" className={'st-filter' + (tab === k ? ' st-filter-on' : '')} aria-pressed={tab === k} onClick={() => setTab(k)}>{label}</button>
  )
  return (
    <div className="sx-page">
      <StaffHead title={V.title} sub={V.sub}>
        <div className="sx-seg" role="group" aria-label={V.title}>
          {filterBtn('planned', V.tabs.planned)}
          {filterBtn('recent', V.tabs.recent)}
        </div>
      </StaffHead>
      {!data ? <Loading error={error} /> : (
        <>
          {data.length > 0 && <StatTiles tiles={[tile('planned', 'var(--d-blue)'), tile('sent', 'var(--st-dot-green)'), tile('failed', 'var(--d-red)'), tile('cancelled', 'var(--d-muted-2)')]} />}
          <CallsList calls={data} onCancel={async (c) => { if (await act(() => post(`/voice-calls/${c.id}/cancel`), V.cancelled)) reload() }} />
        </>
      )}
      {has('secretary') && <YearEndSettings />}
    </div>
  )
}
