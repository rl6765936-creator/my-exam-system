// ניהול כיתות אם (U11, #452): הוספה, עריכת שם ושנת סיום, ומחיקה של כיתה ריקה.
// הכללים (שם כפול, מחיקה חסומה) בשרת – services/home_classes.py. כאן רק מציגות את מה שהשרת אומר.
import { useState } from 'react'
import { del, post, put } from '../api'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Field, Loading, Modal, PageHead, useAct, useOnce, useToast } from '../ui'

export type HomeClassRow = components['schemas']['HomeClassOut']

type Draft = { id?: number; name: string; year: string }

/** שנת סיום מהטופס: ריק = בלי שנה, מספר שלם = השנה, אחרת undefined (שגיאה). */
export function parseYear(v: string): number | null | undefined {
  const t = v.trim()
  if (!t) return null
  return /^\d{4}$/.test(t) ? Number(t) : undefined
}

export function HomeClassesTable({ rows, onEdit, onDelete }: {
  rows: HomeClassRow[]; onEdit: (r: HomeClassRow) => void; onDelete: (r: HomeClassRow) => void
}) {
  if (!rows.length) return <Empty>{T.homeClasses.empty}</Empty>
  return (
    <div className="t-wrap">
      <table className="t">
        <thead><tr><th>{T.homeClasses.name}</th><th>{T.homeClasses.year}</th><th>{T.homeClasses.students}</th><th>{T.homeClasses.events}</th><th /></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}>
            <td><b>{r.name}</b></td>
            <td className="num">{r.graduation_year ?? <span className="faint">{T.homeClasses.noYear}</span>}</td>
            <td className="num">{r.student_count}</td>
            <td className="num">{r.event_count}</td>
            <td className="row">
              <button className="btn sm" aria-label={`${T.homeClasses.edit} ${r.name}`} onClick={() => onEdit(r)}>{T.homeClasses.edit}</button>
              {/* כיתה שאי אפשר למחוק: הלחיצה מציגה את הסיבה (כמה תלמידות משויכות), בלי לשאול את השרת */}
              <button className="btn sm ghost" aria-label={`${T.homeClasses.delete} ${r.name}`}
                title={r.delete_block ?? undefined} onClick={() => onDelete(r)}>{T.homeClasses.delete}</button>
            </td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

export function HomeClassForm({ draft, onClose, onSaved }: { draft: Draft; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState(draft)
  const act = useAct()
  const [busy, once] = useOnce()
  const year = parseYear(f.year)
  const save = () => once(async () => {
    const body = { name: f.name, graduation_year: year }
    const ok = await act(() => (f.id ? put(`/home-classes/${f.id}`, body) : post('/home-classes', body)),
      f.id ? T.homeClasses.saved : T.homeClasses.added)
    if (ok) onSaved()
  })
  return (
    <Modal title={f.id ? T.homeClasses.editTitle(draft.name) : T.homeClasses.newTitle} onClose={onClose}>
      <div className="stack">
        <Field label={T.homeClasses.name} required>
          <input type="text" maxLength={100} autoFocus value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        </Field>
        <Field label={T.homeClasses.year} hint={T.homeClasses.yearHint} error={year === undefined ? T.homeClasses.badYear : undefined}>
          <input type="text" inputMode="numeric" dir="ltr" value={f.year} onChange={(e) => setF({ ...f, year: e.target.value })} />
        </Field>
        <div className="row">
          <button className="btn primary" disabled={busy || !f.name.trim() || year === undefined} onClick={save}>
            {f.id ? T.homeClasses.save : T.homeClasses.add}
          </button>
          <button className="btn" onClick={onClose}>{T.homeClasses.cancel}</button>
        </div>
      </div>
    </Modal>
  )
}

export default function HomeClasses() {
  const { data, error, reload } = useApi<HomeClassRow[]>('/home-classes')
  const [draft, setDraft] = useState<Draft | null>(null)
  const act = useAct()
  const toast = useToast()
  const remove = async (r: HomeClassRow) => {
    if (r.delete_block) return toast(r.delete_block, true)
    if (!window.confirm(T.homeClasses.confirmDelete(r.name))) return
    if (await act(() => del(`/home-classes/${r.id}`), T.homeClasses.deleted)) reload()
  }
  return (
    <div>
      <PageHead title={T.homeClasses.title} sub={T.homeClasses.sub}>
        <button className="btn primary" onClick={() => setDraft({ name: '', year: '' })}>{T.homeClasses.newClass}</button>
      </PageHead>
      {!data ? <Loading error={error} /> : (
        <div className="stack">
          {!!data.length && <span className="faint">{T.homeClasses.count(data.length)}</span>}
          <HomeClassesTable rows={data} onEdit={(r) => setDraft({ id: r.id, name: r.name, year: r.graduation_year ? String(r.graduation_year) : '' })} onDelete={remove} />
        </div>
      )}
      {draft && <HomeClassForm draft={draft} onClose={() => setDraft(null)} onSaved={() => { setDraft(null); reload() }} />}
    </div>
  )
}
