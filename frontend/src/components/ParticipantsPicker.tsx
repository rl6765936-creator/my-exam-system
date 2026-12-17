// רשימת משתתפות בטופס האירוע (משימה 018, עסקי §5.1.4).
// ברירת מחדל: כל הקבוצה. אפשר להוציא תלמידות (הוצאה ידנית), ולהוסיף רק מהמועמדות שהשרת מחזיר –
// תלמידות הקבוצות שבאחריות המרכזת (/participant-candidates). ההגנה האמיתית בשרת.
import { useState } from 'react'
import { T } from '../texts'

export type GroupStudent = { id: number; full_name: string }
export type Candidate = { student_id: number; name: string; national_id: string; groups: string[] }

const t = T.participants

export default function ParticipantsPicker({ groupStudents, candidates, exclude, add, onExclude, onAdd }: {
  groupStudents: GroupStudent[]
  candidates: Candidate[] | null
  exclude: number[]
  add: number[]
  onExclude: (ids: number[]) => void
  onAdd: (ids: number[]) => void
}) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const inGroup = new Set(groupStudents.map((s) => s.id))
  const others = (candidates || []).filter((c) => !inGroup.has(c.student_id))
  const shown = others.filter((c) => !q.trim() || c.name.includes(q.trim()) || c.national_id.includes(q.trim()))
  const excluded = exclude.filter((id) => inGroup.has(id))
  const added = add.filter((id) => !inGroup.has(id))
  const toggle = (list: number[], id: number, on: boolean) => (on ? [...list, id] : list.filter((x) => x !== id))

  return (
    <div className="stack-sm">
      <div className="row wrap">
        <b>{t.summary(groupStudents.length - excluded.length, groupStudents.length)}</b>
        {excluded.length > 0 && <span className="tag">{t.excludedCount(excluded.length)}</span>}
        {added.length > 0 && <span className="tag mark">{t.addedCount(added.length)}</span>}
        <button type="button" className="btn sm ghost" onClick={() => setOpen(!open)}>{open ? t.hide : t.show}</button>
      </div>
      {open && (
        <>
          <div>
            <b>{t.groupTitle}</b>
            <div className="faint">{t.groupHint}</div>
            <div style={{ columns: 3, marginTop: 8 }}>
              {groupStudents.map((s) => {
                const out = exclude.includes(s.id)
                return (
                  <label key={s.id} className="check" style={{ display: 'flex' }}>
                    <input type="checkbox" aria-label={s.full_name} checked={!out}
                      onChange={(e) => onExclude(toggle(exclude, s.id, !e.target.checked))} />
                    {' '}{s.full_name}{out && <span className="tag" style={{ marginInlineStart: 6 }}>{t.excluded}</span>}
                  </label>
                )
              })}
            </div>
          </div>
          <div>
            <b>{t.addTitle}</b>
            <div className="faint">{t.addHint}</div>
            {others.length === 0 ? <div className="empty">{t.noCandidates}</div> : (
              <>
                <input type="search" placeholder={t.search} value={q} onChange={(e) => setQ(e.target.value)} style={{ marginTop: 6 }} />
                <div style={{ maxHeight: 220, overflow: 'auto', columns: 2, marginTop: 8 }}>
                  {shown.map((c) => {
                    const label = `${c.name} (${c.groups.join(', ')})`
                    return (
                      <label key={c.student_id} className="check" style={{ display: 'flex' }}>
                        <input type="checkbox" aria-label={label} checked={add.includes(c.student_id)}
                          onChange={(e) => onAdd(toggle(add, c.student_id, e.target.checked))} /> {label}
                      </label>
                    )
                  })}
                </div>
              </>
            )}
          </div>
        </>
      )}
    </div>
  )
}
