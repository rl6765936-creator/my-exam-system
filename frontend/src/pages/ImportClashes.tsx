import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { post } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead, useAct } from '../ui'

export type ImportClash = {
  id: number
  import_id: number | null
  resolved: boolean
  subkind_label: string
  students: number
  event_id: number
  event: string
  event_date: string
  group: string
  owner: string
  other_id: number | null
  other: string | null
  other_date: string | null
  other_group: string | null
  other_owner: string | null
}

/** טבלת התנגשויות מהלוח המיובא: דוח אחרי ייבוא (Imports) והמסך המרכז (F12). */
export function ClashTable({ items, onKeep }: { items: ImportClash[]; onKeep?: (c: ImportClash) => void }) {
  const C = T.importClashes.cols
  return (
    <div className="t-wrap">
      <table className="t">
        <thead><tr><th>{C.event}</th><th>{C.other}</th><th>{C.date}</th><th>{C.kind}</th><th>{C.students}</th><th>{C.owners}</th><th>{C.state}</th>{onKeep && <th />}</tr></thead>
        <tbody>{items.map((c) => (
          <tr key={c.id} data-clash={c.id}>
            <td><Link to={`/events/${c.event_id}`}>{c.event}</Link><div className="faint">{c.group}</div></td>
            <td>{c.other_id ? <Link to={`/events/${c.other_id}`}>{c.other}</Link> : c.other}<div className="faint">{c.other_group}</div></td>
            <td className="num"><HDate d={c.event_date} />{c.other_date && c.other_date !== c.event_date && <div className="faint num"><HDate d={c.other_date} /></div>}</td>
            <td>{c.subkind_label}</td>
            <td className="num">{c.students}</td>
            <td>{c.owner}{c.other_owner && c.other_owner !== c.owner && <div className="faint">{c.other_owner}</div>}</td>
            <td><span className={`tag ${c.resolved ? 'ok' : 'bad'}`}>{c.resolved ? T.importClashes.resolved : T.importClashes.open}</span></td>
            {onKeep && <td>{!c.resolved && <button className="btn sm" onClick={() => onKeep(c)}>{T.importClashes.keep}</button>}</td>}
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

/** המסך שמרכז את ההתנגשויות מהלוח המיובא (E8, ממצא F12). מזכירות רואות הכול, מרכזת – רק את שלה. */
export default function ImportClashes() {
  const { has } = useAuth()
  const act = useAct()
  const [params] = useSearchParams()
  const importId = params.get('import_id')
  const [withResolved, setWithResolved] = useState(false)
  const q = new URLSearchParams()
  if (importId) q.set('import_id', importId)
  if (withResolved) q.set('include_resolved', 'true')
  const { data, error, reload } = useApi<{ total: number; items: ImportClash[] }>(`/import-clashes?${q}`)
  const I = T.importClashes
  const keep = async (c: ImportClash) => {
    if (await act(() => post(`/clashes/${c.id}/keep`), I.kept)) reload()
  }
  return (
    <div className="stack">
      <PageHead title={I.title} sub={has('secretary') ? I.subAll : I.subMine} />
      <div className="row wrap">
        {importId && <><span className="tag">{I.ofImport(Number(importId))}</span><Link to="/import-clashes">{I.allImports}</Link></>}
        <label className="row"><input type="checkbox" checked={withResolved} onChange={(e) => setWithResolved(e.target.checked)} /> {I.showResolved}</label>
      </div>
      {!data ? <Loading error={error} /> : !data.items.length ? <Empty>{I.empty}</Empty>
        : <ClashTable items={data.items} onKeep={has('coordinator') ? keep : undefined} />}
    </div>
  )
}
