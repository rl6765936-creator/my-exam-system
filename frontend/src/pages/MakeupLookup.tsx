// "חובה להגיע אליה" (M4, #153; הצעת האפיון 18.12 §4): התלמידה מגיעה למרכזת, והמרכזת מקלידה את תעודת הזהות
// שלה ורואה את בקשות ההשלמה שממתינות לאישורה, עם היום והסיבה שהתלמידה כתבה. האישור – באותה טבלה.
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { Empty, Field, PageHead, useAct } from '../ui'

const M = T.makeups
type Found = { student: { id: number; name: string; national_id: string; home_class: string | null } | null; requests: EligibilityRow[] }

export default function MakeupLookup() {
  const act = useAct()
  const [nid, setNid] = useState('')
  const [found, setFound] = useState<Found | null>(null)
  const search = async (value = nid) => {
    const r = await act(() => api<Found>(`/makeup-requests/by-student?national_id=${encodeURIComponent(value.trim())}`))
    setFound(r ?? null)
  }
  // מהחיפוש המהיר (U6, #445): הת"ז מגיעה ב-state של הניווט (לא בכתובת), ממלאת את השדה ומחפשת מיד
  const loc = useLocation()
  const prefill = (loc.state as { prefill?: string } | null)?.prefill
  useEffect(() => {
    if (!prefill) return
    setNid(prefill)
    search(prefill)
  }, [prefill, loc.key]) // eslint-disable-line
  return (
    <div className="stack">
      <PageHead title={M.lookupTitle} sub={M.lookupSub} />
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (nid.trim()) search() }}>
        <Field label={M.lookupLabel}>
          <input value={nid} onChange={(e) => setNid(e.target.value)} inputMode="numeric" autoComplete="off" />
        </Field>
        <button className="btn primary" type="submit" disabled={!nid.trim()}>{M.lookupBtn}</button>
      </form>
      {found && !found.student && <Empty>{M.lookupNotFound}</Empty>}
      {found?.student && (
        <div className="stack-sm">
          <h3>{found.student.name} <span className="faint num">{maskNationalId(found.student.national_id)}</span>
            {found.student.home_class && <span className="faint"> · {found.student.home_class}</span>}</h3>
          {!found.requests.length ? <Empty>{M.lookupNone}</Empty> : (
            <div className="t-wrap"><EligibilityTable rows={found.requests} onDone={search} /></div>
          )}
        </div>
      )}
    </div>
  )
}
