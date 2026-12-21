import { useEffect, useState } from 'react'
import { put } from '../api'
import { useApi } from '../hooks'
import { T } from '../texts'
import { StaffHead, StaffPanel } from '../components/StaffUI'
import { Field, Loading, Seg, useAct } from '../ui'
import '../design-staff-admin.css'
import '../design-staff-makeups.css'

/** ההגדרות שלי – הגדרות אישיות של מרכזת (U2 #185, הצעת האפיון 18.12 §5).
 *  המסך נבנה מהרשימה שהשרת מחזיר (services/coordinator_prefs.REGISTRY), כך שהגדרה חדשה מסוג קיים
 *  מופיעה כאן בלי שינוי בקוד. ההרשאה בשרת: רק המרכזת עצמה. */

const M = T.mySettings

export type PrefItem = {
  key: string
  label: string
  group: string
  help: string
  kind: 'weekday_times' | 'choice' | 'multi' | 'bool' | 'text' | 'int'
  value: any
  default: any
  choices: { value: string; label: string }[]
  weekdays?: { value: string; label: string }[]
  max_length: number | null
  min: number | null
  max: number | null
}

export function PrefInput({ it, v, set }: { it: PrefItem; v: any; set: (x: any) => void }) {
  const id = `pref-${it.key}`
  if (it.kind === 'weekday_times')
    return (
      <div className="stack-sm">
        <small className="st-help">{M.defaultTime(it.default)}</small>
        {(it.weekdays ?? []).map((d) => (
          <div className="row" key={d.value}>
            <label htmlFor={`${id}-${d.value}`} style={{ width: 70 }}>{d.label}</label>
            <input id={`${id}-${d.value}`} type="time" value={v?.[d.value] ?? ''} title={M.defaultTime(it.default)}
              onChange={(e) => set({ ...v, [d.value]: e.target.value })} />
            {v?.[d.value] ? (
              <button type="button" className="st-btn st-btn-sm" onClick={() => { const n = { ...v }; delete n[d.value]; set(n) }}>{M.useDefault}</button>
            ) : null}
          </div>
        ))}
      </div>
    )
  if (it.kind === 'choice')
    return <Seg value={v} onChange={set} options={it.choices.map((c) => [c.value, c.label] as [string, string])} />
  if (it.kind === 'multi') {
    const chosen: string[] = Array.isArray(v) ? v : []
    return (
      <div className="stack-sm" role="group" aria-label={it.label}>
        {it.choices.map((c) => (
          <label key={c.value} className="row">
            <input type="checkbox" checked={chosen.includes(c.value)}
              onChange={(e) => set(e.target.checked ? [...chosen, c.value] : chosen.filter((x) => x !== c.value))} />
            <span>{c.label}</span>
          </label>
        ))}
      </div>
    )
  }
  if (it.kind === 'bool') return <Seg value={v ? 1 : 0} onChange={(x) => set(x === 1)} options={[[1, M.on], [0, M.off]]} />
  if (it.kind === 'int')
    return (
      <input id={id} type="number" className="num" style={{ width: 100 }} min={it.min ?? undefined} max={it.max ?? undefined}
        value={v ?? ''} placeholder={M.notSet} onChange={(e) => set(e.target.value === '' ? null : Number(e.target.value))} />
    )
  return (
    <div className="stack-sm">
      <textarea id={id} rows={3} value={v ?? ''} maxLength={it.max_length ?? undefined} onChange={(e) => set(e.target.value)} />
      {it.max_length && <div className="faint">{M.chars((v ?? '').length, it.max_length)}</div>}
    </div>
  )
}

type SecretariesData = { secretary_ids: number[]; options: { id: number; full_name: string }[] }

/** המזכירות שלי (U5, #412): מי פועלת בשמי. בלי סימון – המרכזת עושה את העבודה בעצמה. */
export function MySecretaries() {
  const act = useAct()
  const { data, setData } = useApi<SecretariesData>('/me/secretaries')
  const [chosen, setChosen] = useState<number[]>([])
  useEffect(() => {
    if (data) setChosen(data.secretary_ids)
  }, [data])
  if (!data) return null
  const changed = JSON.stringify([...chosen].sort()) !== JSON.stringify([...data.secretary_ids].sort())
  const save = async () => {
    const res = await act(() => put<SecretariesData>('/me/secretaries', { secretary_ids: chosen }), M.secretariesSaved)
    if (res) setData(res)
  }
  return (
    <div className="st-card stack" data-section="secretaries">
      <h2 className="st-section-h">{M.secretariesTitle}</h2>
      <p className="faint">{M.secretariesHelp}</p>
      {data.options.length === 0 ? <span className="faint">{M.noSecretaries}</span> : (
        <div className="stack-sm" role="group" aria-label={M.secretariesTitle}>
          {data.options.map((o) => (
            <label key={o.id} className="row">
              <input type="checkbox" checked={chosen.includes(o.id)}
                onChange={(e) => setChosen(e.target.checked ? [...chosen, o.id] : chosen.filter((x) => x !== o.id))} />
              <span>{o.full_name}</span>
            </label>
          ))}
        </div>
      )}
      {changed && (
        <div className="row">
          <button className="st-btn st-btn-primary" onClick={save}>{M.secretariesSave}</button>
          <button className="st-btn" onClick={() => setChosen(data.secretary_ids)}>{M.reset}</button>
        </div>
      )}
    </div>
  )
}

export default function MySettings() {
  const act = useAct()
  const { data, error, setData } = useApi<PrefItem[]>('/me/coordinator-settings')
  const [values, setValues] = useState<Record<string, any>>({})
  const [tab, setTab] = useState('')
  useEffect(() => {
    if (data) setValues(Object.fromEntries(data.map((x) => [x.key, x.value])))
  }, [data])
  if (!data) return <Loading error={error} />

  const changed = data.filter((x) => JSON.stringify(values[x.key]) !== JSON.stringify(x.value))
  const save = async () => {
    const body = { values: Object.fromEntries(changed.map((x) => [x.key, values[x.key]])) }
    const res = await act(() => put<PrefItem[]>('/me/coordinator-settings', body), M.saved)
    if (res) setData(res)
  }
  const groups = [...new Set(data.map((x) => x.group))]
  const SEC = '__secretaries'
  const cur = tab === SEC || groups.includes(tab) ? tab : groups[0]
  return (
    <div className="sa-page sa-settings">
      <StaffHead title={M.title} sub={M.sub} />
      <StaffPanel label={M.title} activeTab={cur} onTab={setTab}
        tabs={[...groups.map((g) => ({ key: g, label: g })), { key: SEC, label: M.secretariesTitle }]}>
        {cur === SEC ? <div className="sa-set-body"><MySecretaries /></div> : (
          <>
            <div className="sa-set-body">
              {data.filter((x) => x.group === cur).map((it) => {
                const input = <PrefInput it={it} v={values[it.key]} set={(x) => setValues((s) => ({ ...s, [it.key]: x }))} />
                // שעה לכל יום: כמה שדות, ולכן קבוצה ולא <label> אחת
                if (it.kind === 'weekday_times' || it.kind === 'multi')
                  return (
                    <div key={it.key} className="sa-row">
                      <div className="field" role="group" aria-label={it.label}>
                        <span>{it.label}</span>
                        {input}
                        {it.help && <small>{it.help}</small>}
                      </div>
                    </div>
                  )
                return (
                  <div key={it.key} className="sa-row">
                    <Field as={it.kind === 'bool' || it.kind === 'choice' ? 'group' : 'label'} label={it.label} hint={it.help || undefined}>
                      {input}
                      {it.key === 'makeups.approval_mode' && values[it.key] === 'in_person' && <div className="faint">{M.inPersonHint}</div>}
                    </Field>
                  </div>
                )
              })}
            </div>
            <div className="sa-sticky-bottom">
              <button className="st-btn st-btn-primary" disabled={!changed.length} onClick={save}>{M.save}</button>
              {changed.length > 0 && (
                <button className="st-btn" onClick={() => setValues(Object.fromEntries(data.map((x) => [x.key, x.value])))}>{M.reset}</button>
              )}
              <span className="sa-sticky-state">{M.saveHint}</span>
            </div>
          </>
        )}
      </StaffPanel>
    </div>
  )
}
