// "חובה להגיע אליה" (M4, #153; הצעת האפיון 18.12 §4): התלמידה מגיעה למרכזת, והמרכזת מקלידה את תעודת הזהות
// שלה ורואה את בקשות ההשלמה שממתינות לאישורה, עם היום והסיבה שהתלמידה כתבה. האישור – באותה טבלה.
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'
import { StaffEmpty, StaffHead } from '../components/StaffUI'
import '../design-staff-makeups.css'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { useAct } from '../ui'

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
    <div>
      <StaffHead title={M.lookupTitle} sub={M.lookupSub} />
      <form className="st-card st-form-row" aria-label={T.staffMakeups.lookupCard} onSubmit={(e) => { e.preventDefault(); if (nid.trim()) search() }}>
        <label className="st-field">
          <span>{M.lookupLabel}</span>
          <input className="st-input" value={nid} onChange={(e) => setNid(e.target.value)} inputMode="numeric" autoComplete="off" />
        </label>
        <button className="st-btn st-btn-primary" type="submit" disabled={!nid.trim()}>{M.lookupBtn}</button>
      </form>
      {found && !found.student && <StaffEmpty title={M.lookupNotFound} />}
      {found?.student && (
        <section aria-label={T.staffMakeups.lookupResult}>
          <div className="st-student-head">
            <h2>{found.student.name}</h2>
            <span className="faint num">{maskNationalId(found.student.national_id)}</span>
            {found.student.home_class && <span className="faint">· {found.student.home_class}</span>}
          </div>
          {!found.requests.length ? <StaffEmpty title={M.lookupNone} /> : (
            <div className="st-flush t-wrap"><EligibilityTable rows={found.requests} onDone={search} /></div>
          )}
        </section>
      )}
    </div>
  )
}
