import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { post, put } from '../api'
import { useApi } from '../hooks'
import { Field, Loading, Modal, useAct } from '../ui'
import { Chip, DefList, StaffEmpty, StaffHead, StaffPanel, StaffRow, usePaged } from '../components/StaffUI'
import '../design-staff-students.css'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { OpenRequestModal } from '../components/OpenRequestModal'

export default function Students() {
  const [q, setQ] = useState('')
  // מהחיפוש המהיר (U6, #445): שם התלמידה מגיע ב-state של הניווט וממלא את שדה החיפוש
  const loc = useLocation()
  const prefill = (loc.state as { prefill?: string } | null)?.prefill
  useEffect(() => { if (prefill) setQ(prefill) }, [prefill, loc.key])
  const [tab, setTab] = useState('all')
  const base = useApi<any>('/basedata')
  const { data, error, reload } = useApi<any[]>(`/students?q=${encodeURIComponent(q)}`)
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
  const all = data ?? []
  const classNames: string[] = []
  for (const c of base.data?.home_classes ?? []) if (all.some((s) => s.home_class === c.name && s.status !== 'graduate')) classNames.push(c.name)
  for (const s of all) if (s.home_class && s.status !== 'graduate' && !classNames.includes(s.home_class)) classNames.push(s.home_class)
  const grads = all.filter((s) => s.status === 'graduate')
  const shown = tab === 'all' ? all : tab === 'grad' ? grads : all.filter((s) => s.status !== 'graduate' && `c:${s.home_class}` === tab)
  const { pageItems, pager } = usePaged(shown, undefined, tab + q)
  const sel = all.find((s) => s.id === selId) ?? null
  return (
    <div>
      <StaffHead title={T.students.title} sub={X.searchSub}>
        <Link className="st-btn" to="/secretary/student-passwords">{T.studentPasswords.open}</Link>
        <button type="button" className="st-btn st-btn-yellow" onClick={() => setEdit({})}>{T.students.newStudent}</button>
      </StaffHead>
      <div className="sx-searchbar">
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" /></svg>
        <input type="search" aria-label={T.students.search} placeholder={X.searchPlaceholder} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {!data ? <Loading error={error} /> : (
        <StaffPanel label={X.listLabel} activeTab={tab} onTab={setTab} pager={pager}
          tabs={[
            { key: 'all', label: X.tabAll, count: all.length },
            ...classNames.map((c) => ({ key: `c:${c}`, label: c, count: all.filter((s) => s.status !== 'graduate' && s.home_class === c).length })),
            { key: 'grad', label: X.tabGraduates, count: grads.length },
          ]}
          empty={<StaffEmpty title={T.students.empty} />}>
          {pageItems.length ? pageItems.map((s, i) => (
            <StaffRow key={s.id} name={s.full_name} avatar={s.full_name.trim().charAt(0)} avatarIdx={i}
              sub={[s.home_class || X.noClass, s.specializations.length ? s.specializations.map((x: any) => x.name).join(', ') : X.noSpecs].join(' · ')}
              chips={s.status === 'graduate' ? <Chip tone="yellow">{T.students.graduate}</Chip> : undefined}
              action={<button type="button" className="st-btn st-btn-sm" data-testid={`stu-item-${s.id}`} aria-label={`${X.details}: ${s.full_name}`} onClick={() => setSelId(s.id)}>{X.details}</button>} />
          )) : undefined}
        </StaffPanel>
      )}
      {sel && (
        <Modal title={sel.full_name} onClose={() => setSelId(null)}>
          <div className="stack" aria-live="polite">
            <div className="st-detail-sub">{sel.status === 'graduate' ? T.students.graduate : X.active}</div>
            <DefList rows={[
              [T.students.colId, <span className="sx-id">{maskNationalId(sel.national_id)}</span>],
              [T.students.colHomeClass, sel.home_class],
              [T.students.colSpecs, sel.specializations.length ? sel.specializations.map((x: any) => x.name).join(', ') : X.noSpecs],
              [T.students.colPhone, sel.phone ? <span className="st-num" dir="ltr">{sel.phone}</span> : null],
              [T.students.email, sel.email ? <span dir="ltr">{sel.email}</span> : null],
              [T.students.graduationYear, sel.graduation_year ? <span className="st-num">{sel.graduation_year}</span> : null],
            ]} />
            <div className="st-actions">
              <button type="button" className="st-btn st-btn-primary" onClick={() => { setEdit(sel); setSelId(null) }}>{T.students.edit}</button>
              {sel.status !== 'graduate' && <button type="button" className="st-btn" onClick={() => resetPassword(sel)}>{T.auth.resetStudent}</button>}
              <button type="button" className="st-btn" onClick={() => { setOnBehalf({ id: sel.id, name: sel.full_name }); setSelId(null) }}>{T.makeups.onBehalf}</button>
            </div>
          </div>
        </Modal>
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
