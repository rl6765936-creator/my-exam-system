import { useEffect, useState } from 'react'
import { put } from '../api'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Loading, PageHead, Seg, useAct } from '../ui'
import { T } from '../texts'

/** הגדרות מערכת (משימה 106; אפיון טכנולוגי §14). תפקיד-על – גם בשרת. מזכירה עורכת רק את צינתוק סוף השנה,
 * במסך הצינתוקים (FIX36, החלטה 1060). */

export type Item = {
  key: string
  label: string
  group: string
  source: string
  kind: 'int' | 'bool' | 'time' | 'choice' | 'choice_list' | 'str_list' | 'day_month_list' | 'text'
  value: any
  default: any
  min: number | null
  max: number | null
  nullable: boolean
  choices: { value: string; label: string }[]
  updated_at: string | null
  updated_by: string | null
}

// ---- המרה בין הערך השמור לטקסט בשדה ----
const dayMonthText = (v: number[][]) => v.map(([d, m]) => `${d}.${m}`).join(', ')
const parseDayMonth = (s: string) =>
  s.split(/[,،\s]+/).filter(Boolean).map((x) => x.split('.').map((n) => Number(n)))

function show(it: Item, v: any): string {
  if (v === null || v === undefined) return T.systemSettings.none
  if (it.kind === 'bool') return v ? T.systemSettings.yes : T.systemSettings.no
  if (it.kind === 'choice') return it.choices.find((c) => c.value === v)?.label ?? String(v)
  if (it.kind === 'choice_list') return v.length ? v.map((x: string) => it.choices.find((c) => c.value === x)?.label ?? x).join(' · ') : T.systemSettings.empty
  if (it.kind === 'str_list') return v.join(' · ')
  if (it.kind === 'day_month_list') return dayMonthText(v)
  if (it.kind === 'text') return v || T.systemSettings.textEmpty
  return String(v)
}

export function Editor({ it, onSaved }: { it: Item; onSaved: () => void }) {
  const act = useAct()
  const [v, setV] = useState<any>(it.value)
  const [text, setText] = useState('')
  useEffect(() => {
    setV(it.value)
    setText(it.kind === 'str_list' ? it.value.join('\n') : it.kind === 'day_month_list' ? dayMonthText(it.value) : '')
  }, [it])

  const value = () => {
    if (it.kind === 'str_list') return text.split('\n').map((x) => x.trim()).filter(Boolean)
    if (it.kind === 'day_month_list') return parseDayMonth(text)
    if (it.kind === 'int') return v === '' || v === null ? null : Number(v)
    if (it.kind === 'text') return String(v ?? '').trim().split(/\s+/).filter(Boolean).join(' ') // כמו הנרמול בשרת
    return v
  }
  const dirty = JSON.stringify(value()) !== JSON.stringify(it.value)
  const save = async () => {
    if (await act(() => put(`/settings/${it.key}`, { value: value() }), T.systemSettings.saved)) onSaved()
  }

  let input
  if (it.kind === 'bool') input = <Seg value={v ? 1 : 0} onChange={(x) => setV(x === 1)} options={[[1, T.systemSettings.yes], [0, T.systemSettings.no]]} />
  else if (it.kind === 'choice') input = <Seg value={v} onChange={setV} options={it.choices.map((c) => [c.value, c.label] as [string, string])} />
  else if (it.kind === 'choice_list')
    input = (
      <span className="row wrap">
        {it.choices.map((c) => (
          <label key={c.value} className="check">
            <input type="checkbox" checked={v.includes(c.value)}
              onChange={(e) => setV(e.target.checked ? it.choices.map((x) => x.value).filter((x) => x === c.value || v.includes(x)) : v.filter((x: string) => x !== c.value))} /> {c.label}
          </label>
        ))}
      </span>
    )
  else if (it.kind === 'time') input = <input type="time" value={v} onChange={(e) => setV(e.target.value)} />
  else if (it.kind === 'str_list')
    input = <textarea rows={Math.max(3, text.split('\n').length)} value={text} onChange={(e) => setText(e.target.value)} aria-describedby={`h-${it.key}`} />
  else if (it.kind === 'text') // U16 (#457): טקסט חופשי בשורה אחת, ריק מותר
    input = <input type="text" aria-label={it.label} value={v ?? ''} maxLength={it.max ?? undefined} onChange={(e) => setV(e.target.value)} style={{ width: 260 }} />
  else if (it.kind === 'day_month_list')
    input = <input type="text" value={text} onChange={(e) => setText(e.target.value)} placeholder="1.9, 1.3" dir="ltr" style={{ width: 160 }} />
  else
    input = (
      <span className="row">
        <input type="number" className="num" style={{ width: 100 }} min={it.min ?? undefined} max={it.max ?? undefined}
          value={v ?? ''} disabled={it.nullable && v === null} onChange={(e) => setV(e.target.value)} />
        {it.nullable && (
          <label className="check"><input type="checkbox" checked={v === null} onChange={(e) => setV(e.target.checked ? null : it.min ?? 1)} /> {T.systemSettings.noLimit}</label>
        )}
      </span>
    )

  return (
    <tr>
      <td>
        <b>{it.label}</b>
        <div className="faint">{it.source} · {T.systemSettings.default} {show(it, it.default)}</div>
        {it.kind === 'str_list' && <div className="faint" id={`h-${it.key}`}>{T.systemSettings.strListHint}</div>}
        {it.kind === 'day_month_list' && <div className="faint">{T.systemSettings.dayMonthHint}</div>}
        {it.kind === 'text' && it.max && <div className="faint">{T.systemSettings.textMax(it.max)}</div>}
      </td>
      <td>{input}</td>
      <td className="faint">{it.updated_at ? <>{it.updated_by}<br /><span className="num"><HDate at={it.updated_at} /></span></> : T.systemSettings.notChanged}</td>
      <td style={{ whiteSpace: 'nowrap' }}>
        <button className="btn sm primary" disabled={!dirty} onClick={save}>{T.systemSettings.save}</button>{' '}
        {dirty && <button className="btn sm ghost" onClick={() => { setV(it.value); setText(it.kind === 'str_list' ? it.value.join('\n') : it.kind === 'day_month_list' ? dayMonthText(it.value) : '') }}>{T.systemSettings.cancel}</button>}
      </td>
    </tr>
  )
}

export default function SystemSettings() {
  const { data, error, reload } = useApi<Item[]>('/settings')
  if (!data) return <Loading error={error} />
  const groups = [...new Set(data.map((x) => x.group))]
  return (
    <div className="stack">
      <PageHead title={T.systemSettings.title}
        sub={T.systemSettings.sub} />
      {groups.map((g) => (
        <div className="card stack-sm" key={g}>
          <h2>{g}</h2>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>{T.systemSettings.colSetting}</th><th style={{ width: 300 }}>{T.systemSettings.colValue}</th><th style={{ width: 170 }}>{T.systemSettings.colChanged}</th><th style={{ width: 150 }} /></tr></thead>
              <tbody>{data.filter((x) => x.group === g).map((it) => <Editor key={it.key} it={it} onSaved={reload} />)}</tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  )
}
