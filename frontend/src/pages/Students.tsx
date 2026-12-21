import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { post, put } from '../api'
import { useApi } from '../hooks'
import { Empty, Field, Loading, Modal, PageHead, useAct } from '../ui'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { OpenRequestModal } from '../components/OpenRequestModal'

export default function Students() {
  const [q, setQ] = useState('')
  // מהחיפוש המהיר (U6, #445): שם התלמידה מגיע ב-state של הניווט וממלא את שדה החיפוש
  const loc = useLocation()
  const prefill = (loc.state as { prefill?: string } | null)?.prefill
  useEffect(() => { if (prefill) setQ(prefill) }, [prefill, loc.key])
  const [hc, setHc] = useState('')
  const base = useApi<any>('/basedata')
  const { data, error, reload } = useApi<any[]>(`/students?q=${encodeURIComponent(q)}${hc ? `&home_class_id=${hc}` : ''}`)
  const [edit, setEdit] = useState<any>(null)
  const [onBehalf, setOnBehalf] = useState<{ id: number; name: string } | null>(null)
  const [temp, setTemp] = useState<{ name: string; password: string; login: string } | null>(null)
  const act = useAct()
  // איפוס סיסמה לתלמידה (משימה 107): הסיסמה הזמנית מוצגת פעם אחת בלבד
  const resetPassword = async (s: any) => {
    if (!window.confirm(T.auth.resetStudentConfirm(s.full_name))) return
    const r = await act(() => post<{ temp_password: string; login: string }>(`/students/${s.id}/reset-password`))
    if (r) setTemp({ name: s.full_name, password: r.temp_password, login: r.login })
  }
  return (
    <div>
      <PageHead title={T.students.title} sub={T.students.sub}>
        <Link className="btn" to="/secretary/student-passwords">{T.studentPasswords.open}</Link>
        <button className="btn primary" onClick={() => setEdit({})}>{T.students.newStudent}</button>
      </PageHead>
      <div className="row wrap" style={{ marginBottom: 14 }}>
        <input type="search" placeholder={T.students.search} value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={hc} onChange={(e) => setHc(e.target.value)}><option value="">{T.students.allClasses}</option>{base.data?.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        <span className="faint">{data?.length ?? ''} {T.students.count}</span>
      </div>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{T.students.empty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>{T.students.colName}</th><th>{T.students.colId}</th><th>{T.students.colHomeClass}</th><th>{T.students.colSpecs}</th><th>{T.students.colPhone}</th><th>{T.students.colState}</th><th /></tr></thead>
            <tbody>{data.map((s) => (
              <tr key={s.id}>
                <td><b>{s.full_name}</b></td><td className="num">{maskNationalId(s.national_id)}</td><td>{s.home_class}</td>
                <td>{s.specializations.map((x: any) => x.name).join(', ')}</td><td className="num">{s.phone}</td>
                <td>{s.status === 'graduate' ? <span className="tag mark">{T.students.graduate}</span> : ''}</td>
                <td className="row">
                  <button className="btn sm" onClick={() => setEdit(s)}>{T.students.edit}</button>
                  {s.status !== 'graduate' && <button className="btn sm" onClick={() => resetPassword(s)}>{T.auth.resetStudent}</button>}
                  <button className="btn sm" onClick={() => setOnBehalf({ id: s.id, name: s.full_name })}>{T.makeups.onBehalf}</button>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {temp && (
        <Modal title={T.auth.resetStudentTitle(temp.name)} onClose={() => setTemp(null)}>
          <div className="stack">
            <div className="note">{T.auth.resetStudentNote}</div>
            <div>{T.auth.loginWith}: <b className="num">{temp.login}</b></div>
            <div style={{ fontSize: 28, letterSpacing: 3 }} className="num" dir="ltr"><b>{temp.password}</b></div>
            <button className="btn primary" onClick={() => setTemp(null)}>{T.imports.close}</button>
          </div>
        </Modal>
      )}
      {onBehalf && <OpenRequestModal student={onBehalf} onClose={() => setOnBehalf(null)} />}
      {edit && base.data && <StudentForm s={edit} base={base.data} onClose={() => { setEdit(null); reload() }} />}
    </div>
  )
}

function StudentForm({ s, base, onClose }: { s: any; base: any; onClose: () => void }) {
  const act = useAct()
  const [f, setF] = useState({
    first_name: s.first_name || '', last_name: s.last_name || '', national_id: s.national_id || '', phone: s.phone || '', email: s.email || '',
    home_class_id: s.home_class_id ?? '', specialization_ids: (s.specializations || []).map((x: any) => x.id) as number[], graduation_year: s.graduation_year ?? '',
  })
  const [impact, setImpact] = useState<any>(null)
  const body = { ...f, home_class_id: f.home_class_id || null, graduation_year: f.graduation_year ? Number(f.graduation_year) : null }
  const changedMembership = s.id && (String(s.home_class_id ?? '') !== String(f.home_class_id) ||
    JSON.stringify([...(s.specializations || []).map((x: any) => x.id)].sort()) !== JSON.stringify([...f.specialization_ids].sort()))
  const save = async () => {
    // לפני שמירת שיוך – המזכירה רואה את ההשפעה
    if (changedMembership && !impact) {
      const r = await act(() => post(`/students/impact?student_id=${s.id}`, body))
      if (r) setImpact(r)
      return
    }
    if (await act(() => (s.id ? put(`/students/${s.id}`, body) : post('/students', body)), T.students.saved)) onClose()
  }
  const set = (k: string, v: any) => { setF({ ...f, [k]: v }); setImpact(null) }
  return (
    <Modal title={s.id ? T.students.editTitle(s.full_name) : T.students.newStudent} onClose={onClose}>
      <div className="stack">
        <div className="form-grid">
          <Field label={T.students.firstName}><input type="text" value={f.first_name} onChange={(e) => set('first_name', e.target.value)} /></Field>
          <Field label={T.students.lastName}><input type="text" value={f.last_name} onChange={(e) => set('last_name', e.target.value)} /></Field>
          <Field label={T.students.nationalId}><input type="text" value={f.national_id} onChange={(e) => set('national_id', e.target.value)} /></Field>
          <Field label={T.students.graduationYear}><input type="number" value={f.graduation_year} onChange={(e) => set('graduation_year', e.target.value)} /></Field>
          <Field label={T.students.phone}><input type="text" value={f.phone} onChange={(e) => set('phone', e.target.value)} /></Field>
          <Field label={T.students.email}><input type="text" value={f.email} onChange={(e) => set('email', e.target.value)} /></Field>
          <Field label={T.students.homeClass} className="full">
            <select value={f.home_class_id} onChange={(e) => set('home_class_id', e.target.value ? Number(e.target.value) : '')}>
              <option value="">—</option>{base.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
        </div>
        <Field as="group" label={T.students.specs}>
          <div className="row wrap">
            {base.specializations.filter((sp: any) => sp.active !== false || f.specialization_ids.includes(sp.id)).map((sp: any) => (
              <label key={sp.id} className="check"><input type="checkbox" checked={f.specialization_ids.includes(sp.id)}
                onChange={(e) => set('specialization_ids', e.target.checked ? [...f.specialization_ids, sp.id] : f.specialization_ids.filter((x) => x !== sp.id))} /> {sp.name}</label>
            ))}
          </div>
        </Field>
        {impact && (
          <div className="note">
            <b>{T.students.impactTitle}</b> {T.students.impactAdded}<b className="num">{impact.events_added}</b> {T.students.impactRemoved}<b className="num">{impact.events_removed}</b>.
            {impact.clashes?.length > 0 && <div>{T.students.impactClashes(impact.clashes.length)}</div>}
            <div>{T.students.impactNotice}</div>
          </div>
        )}
        <button className="btn primary" onClick={save}>{changedMembership && !impact ? T.students.checkImpact : T.students.save}</button>
      </div>
    </Modal>
  )
}
