import { useState } from 'react'
import { post, put } from '../api'
import { useApi } from '../hooks'
import { Field, Loading, Modal, useAct } from '../ui'
import { Chip, DefList, StaffEmpty } from '../components/StaffUI'
import '../design-staff-students.css'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { OpenRequestModal } from '../components/OpenRequestModal'

export default function Students() {
  const [q, setQ] = useState('')
  const [hc, setHc] = useState('')
  const base = useApi<any>('/basedata')
  const { data, error, reload } = useApi<any[]>(`/students?q=${encodeURIComponent(q)}${hc ? `&home_class_id=${hc}` : ''}`)
  const [edit, setEdit] = useState<any>(null)
  const [selId, setSelId] = useState<number | null>(null)
  const [onBehalf, setOnBehalf] = useState<{ id: number; name: string } | null>(null)
  const [temp, setTemp] = useState<{ name: string; password: string; login: string } | null>(null)
  const act = useAct()
  const X = T.staffStudents
  // איפוס סיסמה לתלמידה (משימה 107): הסיסמה הזמנית מוצגת פעם אחת בלבד
  const resetPassword = async (s: any) => {
    if (!window.confirm(T.auth.resetStudentConfirm(s.full_name))) return
    const r = await act(() => post<{ temp_password: string; login: string }>(`/students/${s.id}/reset-password`))
    if (r) setTemp({ name: s.full_name, password: r.temp_password, login: r.login })
  }
  const sel = data?.find((s) => s.id === selId) ?? data?.[0] ?? null
  return (
    <div className="st-split sx-split">
      <section className="st-list" aria-label={X.listLabel}>
        <div className="st-list-head">
          <h1>{T.students.title}</h1>
          <p className="st-sub">{T.students.sub}</p>
          <button type="button" className="st-btn st-btn-primary sx-new" onClick={() => setEdit({})}>{T.students.newStudent}</button>
        </div>
        <div className="sx-search">
          <input type="search" className="st-input" aria-label={T.students.search} placeholder={T.students.search} value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="st-input" aria-label={T.students.homeClass} value={hc} onChange={(e) => setHc(e.target.value)}>
            <option value="">{T.students.allClasses}</option>
            {base.data?.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        {!data ? <Loading error={error} /> : !data.length ? null : (
          <ul className="st-items">
            {data.map((s) => (
              <li key={s.id}>
                <button type="button" className={'st-item' + (sel?.id === s.id ? ' st-item-on' : '')} aria-current={sel?.id === s.id ? 'true' : undefined} data-testid={`stu-item-${s.id}`} onClick={() => setSelId(s.id)}>
                  <span>
                    <span className="st-item-name">{s.full_name}</span>
                    <span className="st-item-sub">{s.home_class || X.noClass} · <span className="sx-id">{maskNationalId(s.national_id)}</span></span>
                    {s.status === 'graduate' && <span className="st-item-chips"><Chip tone="yellow">{T.students.graduate}</Chip></span>}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <p className="st-list-foot">{data ? `${data.length} ${T.students.count}` : ''}</p>
      </section>
      <section className="st-detail" aria-live="polite">
        {sel ? (
          <>
            <h2 className="st-detail-title">{sel.full_name}</h2>
            <div className="st-detail-sub">{sel.status === 'graduate' ? T.students.graduate : X.active}</div>
            <DefList rows={[
              [T.students.colId, <span className="sx-id">{maskNationalId(sel.national_id)}</span>],
              [T.students.colHomeClass, sel.home_class],
              [T.students.colSpecs, sel.specializations.length ? sel.specializations.map((x: any) => x.name).join(', ') : X.noSpecs],
              [T.students.colPhone, sel.phone ? <span className="st-num" dir="ltr">{sel.phone}</span> : null],
              [T.students.email, sel.email ? <span dir="ltr">{sel.email}</span> : null],
              [T.students.graduationYear, sel.graduation_year ? <span className="st-num">{sel.graduation_year}</span> : null],
              [T.students.colState, sel.status === 'graduate' ? <Chip tone="yellow">{T.students.graduate}</Chip> : null],
            ]} />
            <div className="st-actions">
              <button type="button" className="st-btn st-btn-primary" onClick={() => setEdit(sel)}>{T.students.edit}</button>
              {sel.status !== 'graduate' && <button type="button" className="st-btn" onClick={() => resetPassword(sel)}>{T.auth.resetStudent}</button>}
              <button type="button" className="st-btn" onClick={() => setOnBehalf({ id: sel.id, name: sel.full_name })}>{T.makeups.onBehalf}</button>
            </div>
          </>
        ) : data ? <StaffEmpty title={data.length ? X.pickOne : T.students.empty}>{data.length ? X.pickOneBody : null}</StaffEmpty> : null}
      </section>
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
