import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { post } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Loading, useAct } from '../ui'
import { Chip, StaffEmpty, StaffHead, StaffPager, StatTiles, usePaged } from '../components/StaffUI'
import '../design-staff-students.css'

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
  const { pageItems, pager } = usePaged(items)
  return (
    <>
    <div className="sx-table-wrap">
      <table className="st-table">
        <thead><tr><th>{C.event}</th><th>{C.other}</th><th>{C.date}</th><th>{C.kind}</th><th>{C.students}</th><th>{C.owners}</th><th>{C.state}</th>{onKeep && <th />}</tr></thead>
        <tbody>{pageItems.map((c) => (
          <tr key={c.id} data-clash={c.id} className={c.resolved ? undefined : 'st-hot'}>
            <td><Link to={`/events/${c.event_id}`}>{c.event}</Link><span className="sx-sub">{c.group}</span></td>
            <td>{c.other_id ? <Link to={`/events/${c.other_id}`}>{c.other}</Link> : c.other}<span className="sx-sub">{c.other_group}</span></td>
            <td className="st-num"><HDate d={c.event_date} />{c.other_date && c.other_date !== c.event_date && <span className="sx-sub st-num"><HDate d={c.other_date} /></span>}</td>
            <td>{c.subkind_label}</td>
            <td className="st-num">{c.students}</td>
            <td>{c.owner}{c.other_owner && c.other_owner !== c.owner && <span className="sx-sub">{c.other_owner}</span>}</td>
            <td><Chip tone={c.resolved ? 'green' : 'red'}>{c.resolved ? T.importClashes.resolved : T.importClashes.open}</Chip></td>
            {onKeep && <td className="st-cell-actions">{!c.resolved && <button type="button" className="st-btn st-btn-sm" onClick={() => onKeep(c)}>{T.importClashes.keep}</button>}</td>}
          </tr>
        ))}</tbody>
      </table>
    </div>
    <StaffPager {...pager} />
    </>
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
  const X = T.staffStudents
  const items = data?.items ?? []
  const open = items.filter((c) => !c.resolved).length
  const done = items.length - open
  const studs = items.filter((c) => !c.resolved).reduce((n, c) => n + c.students, 0)
  const pct = (n: number) => (items.length ? Math.round((n / items.length) * 100) : 0)
  return (
    <div>
      <StaffHead title={I.title} sub={has('secretary') ? I.subAll : I.subMine} />
      {data && items.length > 0 && (
        <StatTiles tiles={[
          { key: 'clash-open', value: open, label: X.tileClashesOpen, pct: pct(open), color: 'var(--d-red)' },
          { key: 'clash-done', value: done, label: X.tileClashesDone, pct: pct(done), color: 'var(--st-dot-green)' },
          { key: 'clash-students', value: studs, label: X.tileClashesStudents, pct: 100, color: 'var(--d-blue)' },
        ]} />
      )}
      <div className="sx-bar">
        {importId && <><Chip>{I.ofImport(Number(importId))}</Chip><Link to="/import-clashes">{I.allImports}</Link></>}
        <label className="sx-check"><input type="checkbox" checked={withResolved} onChange={(e) => setWithResolved(e.target.checked)} /> {I.showResolved}</label>
      </div>
      {!data ? <Loading error={error} /> : !data.items.length ? <StaffEmpty title={I.empty} />
        : <ClashTable items={data.items} onKeep={has('coordinator') ? keep : undefined} />}
    </div>
  )
}
