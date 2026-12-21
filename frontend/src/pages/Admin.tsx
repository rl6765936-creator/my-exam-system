import { useState } from 'react'
import { post, put } from '../api'
import { Chip, StaffEmpty, StaffHead, StatTiles } from '../components/StaffUI'
import { useApi } from '../hooks'
import { Field, Loading, Modal, useAct } from '../ui'
import { T } from '../texts'
import '../design-staff-admin.css'

const ROLES: [string, string][] = [['coordinator', T.admin.roleCoordinator], ['secretary', T.admin.roleSecretary], ['super_role', T.admin.roleSuper]]
const X = T.staffAdmin
const pct = (n: number, of: number) => (of ? (n / of) * 100 : 0)

export default function Admin() {
  const [tab, setTab] = useState<'users' | 'subjects' | 'specs'>('users')
  const users = useApi<any[]>('/admin/users')
  const base = useApi<any>('/basedata')
  const [edit, setEdit] = useState<any>(null)
  const act = useAct()
  const [transfer, setTransfer] = useState<any>(null)
  const [newSub, setNewSub] = useState({ name: '', specialization_id: '', is_kodesh: false })
  const [newSpec, setNewSpec] = useState({ name: '', color: '#2f7d6d' })
  const [editSub, setEditSub] = useState<any>(null)
  const [editSpec, setEditSpec] = useState<any>(null)
  // הורדה מהבחירה והחזרה (FIX71, החלטה 1431). השרת מסרב כשיש מבחנים עתידיים או חובות פתוחות, וההודעה מוצגת
  const setActive = async (kind: 'subjects' | 'specializations', id: number, active: boolean, fem: boolean) => {
    const ok = active ? (fem ? T.admin.restoredFem : T.admin.restored) : (fem ? T.admin.retiredFem : T.admin.retired)
    if (await act(() => post(`/admin/${kind}/${id}/active`, { active }), ok)) base.reload()
  }
  if (!users.data || !base.data) return <Loading error={users.error || base.error} />
  const activeUsers = users.data.filter((u) => u.active)
  const coordinators = activeUsers.filter((u) => u.roles.includes('coordinator')).length
  const activeSubjects = base.data.subjects.filter((s: any) => s.active !== false)
  const noCoord = activeSubjects.filter((s: any) => !s.coordinator_id && !s.coordinator).length
  return (
    <div className="sa-page">
      <StaffHead title={T.admin.title} sub={T.admin.sub}>
        {tab === 'users' && <button className="st-btn st-btn-primary" onClick={() => setEdit({ roles: ['coordinator'], perms: [], specialization_ids: [] })}>{T.admin.newUser}</button>}
      </StaffHead>
      <StatTiles tiles={[
        { key: 'users', value: activeUsers.length, label: X.tileUsers, pct: pct(activeUsers.length, users.data.length) },
        { key: 'coordinators', value: coordinators, label: X.tileCoordinators, pct: pct(coordinators, activeUsers.length), color: 'var(--st-dot-green)' },
        { key: 'subjects', value: activeSubjects.length, label: X.tileSubjects, pct: pct(activeSubjects.length, base.data.subjects.length) },
        { key: 'no-coordinator', value: noCoord, label: X.tileNoCoordinator, pct: pct(noCoord, activeSubjects.length), color: noCoord ? 'var(--d-red)' : 'var(--st-dot-green)' },
      ]} />
      <div className="sa-filters" role="group" aria-label={X.sections}>
        {([['users', T.admin.tabUsers], ['subjects', T.admin.tabSubjects], ['specs', T.admin.tabSpecs]] as ['users' | 'subjects' | 'specs', string][]).map(([k, l]) => (
          <button key={k} type="button" className={'st-filter' + (k === tab ? ' st-filter-on' : '')} aria-pressed={k === tab} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {tab === 'users' && (users.data.length === 0 ? <StaffEmpty title={X.emptyUsers}>{X.emptyUsersBody}</StaffEmpty> : (
        <div className="st-table-wrap">
          <table className="st-table">
            <thead><tr><th>{T.admin.colName}</th><th>{T.admin.colUser}</th><th>{T.admin.colRoles}</th><th>{T.admin.colSubjects}</th><th>{T.admin.colSecretaries}</th><th>{T.admin.colState}</th><th><span className="sr-only">{T.admin.edit}</span></th></tr></thead>
            <tbody>{users.data.map((u) => (
              <tr key={u.id} className={!u.active ? 'dimmed' : undefined}>
                <td><span className="sa-name">{u.full_name}</span><span className="sa-name-sub st-num">{u.phone}</span></td>
                <td className="st-num">{u.username}</td>
                <td><div className="sa-chips">{u.roles.map((r: string) => <Chip key={r}>{ROLES.find((x) => x[0] === r)?.[1] || r}</Chip>)}{u.perms.includes('kodesh') && <Chip tone="yellow">{T.admin.kodeshPerm}</Chip>}</div></td>
                <td className="faint">{u.subjects.join(', ')}</td>
                <td className="faint" data-col="secretaries">{assignmentText(u, users.data!)}</td>
                <td><Chip tone={u.active ? 'green' : 'gray'}>{u.active ? T.admin.active : T.admin.inactive}</Chip></td>
                <td className="st-cell-actions">
                  <button className="st-btn st-btn-sm" onClick={() => setEdit(u)}>{T.admin.edit}</button>{' '}
                  {u.active && <button className="st-link st-link-muted" onClick={async () => { if (await act(() => post(`/admin/users/${u.id}/deactivate`), T.admin.deactivated)) users.reload() }}>{T.admin.deactivate}</button>}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      ))}
      {tab === 'subjects' && (
        <>
          <div className="st-table-wrap">
            <table className="st-table">
              <thead><tr><th>{T.admin.colSubject}</th><th>{T.admin.colSpec}</th><th>{T.admin.colCoordinator}</th><th><span className="sr-only">{T.admin.edit}</span></th></tr></thead>
              <tbody>{base.data.subjects.map((s: any) => (
                <tr key={s.id} className={s.active === false ? 'dimmed' : undefined}>
                  <td><span className="sa-name">{s.name}</span>{s.is_kodesh && <> <Chip>{T.admin.kodesh}</Chip></>}{s.active === false && <> <Chip tone="gray">{T.admin.retired}</Chip></>}</td>
                  <td>{base.data.specializations.find((x: any) => x.id === s.specialization_id)?.name || '—'}</td>
                  <td>{s.coordinator || <Chip tone="red">{T.admin.noCoordinator}</Chip>}</td>
                  <td className="st-cell-actions">
                    <button className="st-btn st-btn-sm" onClick={() => setTransfer(s)}>{s.coordinator_id ? T.admin.transferTo : T.admin.assignCoordinator}</button>{' '}
                    <button className="st-btn st-btn-sm" onClick={() => setEditSub({ id: s.id, name: s.name, specialization_id: s.specialization_id ?? '', is_kodesh: !!s.is_kodesh })}>{T.admin.edit}</button>{' '}
                    <button className="st-link st-link-muted" title={T.admin.retireNote} onClick={() => setActive('subjects', s.id, s.active === false, false)}>{s.active === false ? T.admin.restore : T.admin.retire}</button>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <section className="st-card sa-add" aria-labelledby="sa-new-subject">
            <h2 className="sa-add-title" id="sa-new-subject">{T.admin.newSubject.replace(/:$/, '')}</h2>
            <p className="sa-add-hint">{X.addSubjectHint}</p>
            <div className="sa-add-row">
              <div className="st-field"><input className="st-input" type="text" aria-label={T.admin.subjectName} placeholder={T.admin.name} value={newSub.name} onChange={(e) => setNewSub({ ...newSub, name: e.target.value })} /></div>
              <div className="st-field"><select className="st-input" aria-label={T.admin.colSpec} value={newSub.specialization_id} onChange={(e) => setNewSub({ ...newSub, specialization_id: e.target.value })}><option value="">{T.admin.noSpec}</option>{base.data.specializations.filter((x: any) => x.active !== false).map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></div>
              <label className="check"><input type="checkbox" checked={newSub.is_kodesh} onChange={(e) => setNewSub({ ...newSub, is_kodesh: e.target.checked })} /> {T.admin.kodeshSubject}</label>
              <button className="st-btn st-btn-primary" disabled={!newSub.name.trim()} onClick={async () => { if (await act(() => post('/admin/subjects', { ...newSub, specialization_id: newSub.specialization_id ? Number(newSub.specialization_id) : null }), T.admin.added)) { setNewSub({ name: '', specialization_id: '', is_kodesh: false }); base.reload() } }}>{T.admin.add}</button>
            </div>
          </section>
        </>
      )}
      {tab === 'specs' && (
        <>
          <div className="sa-spec-grid">
            {base.data.specializations.map((s: any) => (
              <div key={s.id} className={'st-card sa-spec' + (s.active === false ? ' dimmed' : '')} style={{ borderRightColor: s.color }}>
                <b>{s.name}{s.active === false && <> <Chip tone="gray">{T.admin.retiredFem}</Chip></>}</b><span className="sa-hex">{s.color}</span>
                <button className="st-btn st-btn-sm" onClick={() => setEditSpec({ id: s.id, name: s.name, color: s.color || '#2f7d6d' })}>{T.admin.edit}</button>
                <button className="st-link st-link-muted" title={T.admin.retireNote} onClick={() => setActive('specializations', s.id, s.active === false, true)}>{s.active === false ? T.admin.restore : T.admin.retire}</button>
              </div>
            ))}
          </div>
          <section className="st-card sa-add" aria-labelledby="sa-new-spec">
            <h2 className="sa-add-title" id="sa-new-spec">{T.admin.newSpec.replace(/:$/, '')}</h2>
            <p className="sa-add-hint">{X.addSpecHint}</p>
            <div className="sa-add-row">
              <div className="st-field"><input className="st-input" type="text" aria-label={T.admin.specName} placeholder={T.admin.name} value={newSpec.name} onChange={(e) => setNewSpec({ ...newSpec, name: e.target.value })} /></div>
              <input type="color" aria-label={T.admin.specColor} value={newSpec.color} onChange={(e) => setNewSpec({ ...newSpec, color: e.target.value })} />
              <button className="st-btn st-btn-primary" disabled={!newSpec.name.trim()} onClick={async () => { if (await act(() => post('/admin/specializations', newSpec), T.admin.addedFem)) { setNewSpec({ name: '', color: '#2f7d6d' }); base.reload() } }}>{T.admin.add}</button>
            </div>
          </section>
        </>
      )}
      {edit && <UserForm u={edit} secretaries={users.data.filter((x) => x.roles.includes('secretary') && x.active && x.id !== edit.id)} specs={base.data.specializations.filter((s: any) => s.active !== false || (edit.specialization_ids || []).includes(s.id))} onClose={() => { setEdit(null); users.reload() }} />}
      {editSub && (
        <Modal title={T.admin.editTitle(editSub.name)} className="sa-modal" onClose={() => setEditSub(null)}>
          <div className="stack">
            <Field label={T.admin.name}><input type="text" value={editSub.name} onChange={(e) => setEditSub({ ...editSub, name: e.target.value })} /></Field>
            <Field label={T.admin.colSpec}>
              <select value={editSub.specialization_id} onChange={(e) => setEditSub({ ...editSub, specialization_id: e.target.value })}>
                <option value="">{T.admin.noSpec}</option>
                {base.data.specializations.filter((x: any) => x.active !== false || String(x.id) === String(editSub.specialization_id)).map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            </Field>
            <label className="check"><input type="checkbox" checked={editSub.is_kodesh} onChange={(e) => setEditSub({ ...editSub, is_kodesh: e.target.checked })} /> {T.admin.kodeshSubject}</label>
            <div className="sa-modal-actions">
              <button className="st-btn st-btn-primary" disabled={!editSub.name.trim()} onClick={async () => {
                const body = { name: editSub.name, specialization_id: editSub.specialization_id ? Number(editSub.specialization_id) : null, is_kodesh: editSub.is_kodesh }
                if (await act(() => put(`/admin/subjects/${editSub.id}`, body), T.admin.saved)) { setEditSub(null); base.reload() }
              }}>{T.admin.save}</button>
            </div>
          </div>
        </Modal>
      )}
      {editSpec && (
        <Modal title={T.admin.editTitle(editSpec.name)} className="sa-modal" onClose={() => setEditSpec(null)}>
          <div className="stack">
            <Field label={T.admin.name}><input type="text" value={editSpec.name} onChange={(e) => setEditSpec({ ...editSpec, name: e.target.value })} /></Field>
            <Field label={T.admin.color}><input type="color" value={editSpec.color} onChange={(e) => setEditSpec({ ...editSpec, color: e.target.value })} /></Field>
            <div className="sa-modal-actions">
              <button className="st-btn st-btn-primary" disabled={!editSpec.name.trim()} onClick={async () => {
                if (await act(() => put(`/admin/specializations/${editSpec.id}`, { name: editSpec.name, color: editSpec.color }), T.admin.saved)) { setEditSpec(null); base.reload() }
              }}>{T.admin.save}</button>
            </div>
          </div>
        </Modal>
      )}
      {transfer && (
        <Modal title={T.admin.transferTitle(transfer.name)} className="sa-modal" onClose={() => setTransfer(null)}>
          <div className="stack">
            <div className="st-notice">{T.admin.transferNote}</div>
            <Field label={T.admin.newCoordinator}>
              <select id="to" defaultValue="">
                <option value="">{T.admin.choose}</option>
                {users.data.filter((u) => u.roles.includes('coordinator') && u.active && u.id !== transfer.coordinator_id).map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
              </select>
            </Field>
            <div className="sa-modal-actions">
              <button className="st-btn st-btn-primary" onClick={async () => {
                const to = Number((document.getElementById('to') as HTMLSelectElement).value)
                if (to && await act(() => post(`/admin/subjects/${transfer.id}/transfer`, { to_user_id: to }), T.admin.transferred)) { setTransfer(null); base.reload(); users.reload() }
              }}>{T.admin.transfer}</button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}

/** שיוך מזכירות למרכזות (U5, #412): למרכזת – המזכירות שלה; למזכירה – המרכזות שהיא פועלת בשמן. */
function assignmentText(u: any, all: any[]): string {
  const names = (ids: number[] = []) => ids.map((id) => all.find((x) => x.id === id)?.full_name).filter(Boolean).join(', ')
  const parts: string[] = []
  if (u.roles.includes('coordinator')) parts.push(names(u.secretary_ids) || T.admin.noSecretary)
  if (u.roles.includes('secretary')) {
    if (u.roles.includes('super_role')) parts.push(T.admin.servesAll)
    else if (u.coordinator_ids?.length) parts.push(names(u.coordinator_ids))
  }
  return parts.join(' · ')
}

function UserForm({ u, specs, secretaries, onClose }: { u: any; specs: any[]; secretaries: any[]; onClose: () => void }) {
  const act = useAct()
  const [sec, setSec] = useState<number[]>(u.secretary_ids || [])
  const secChanged = JSON.stringify([...sec].sort()) !== JSON.stringify([...(u.secretary_ids || [])].sort())
  const save = async () => {
    const res: any = await act(() => (u.id ? put(`/admin/users/${u.id}`, f) : post('/admin/users', f)), T.admin.saved)
    if (!res) return
    const id = u.id ?? res.id
    if (f.roles.includes('coordinator') && secChanged && id && !(await act(() => put(`/admin/users/${id}/secretaries`, { secretary_ids: sec })))) return
    onClose()
  }
  const [f, setF] = useState({ username: u.username || '', full_name: u.full_name || '', password: '', roles: u.roles as string[], perms: u.perms as string[], phone: u.phone || '', email: u.email || '', specialization_ids: u.specialization_ids as number[] })
  const tog = (k: 'roles' | 'perms' | 'specialization_ids', v: any) => setF({ ...f, [k]: (f[k] as any[]).includes(v) ? (f[k] as any[]).filter((x) => x !== v) : [...(f[k] as any[]), v] })
  const isCoord = f.roles.includes('coordinator')
  return (
    <Modal title={u.id ? T.admin.editTitle(u.full_name) : T.admin.newUser} className="sa-modal" onClose={onClose}>
      <div className="stack">
        <div className="form-grid">
          <Field label={T.admin.fullName}><input type="text" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
          <Field label={T.admin.username}><input type="text" value={f.username} disabled={!!u.id} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
          <Field label={T.admin.phone}><input type="text" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
          <Field label={T.admin.email}><input type="text" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
          <Field label={u.id ? T.admin.newPassword : T.admin.initialPassword} className="full"><input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
        </div>
        <div className="sa-modal-section">
          <h3>{X.sectionRoles}</h3>
          <Field as="group" label={T.admin.roles}><div className="row wrap">{ROLES.map(([k, l]) => <label key={k} className="check"><input type="checkbox" checked={f.roles.includes(k)} onChange={() => tog('roles', k)} /> {l}</label>)}</div></Field>
          <label className="check"><input type="checkbox" checked={f.perms.includes('kodesh')} onChange={() => tog('perms', 'kodesh')} /> {T.admin.kodeshPermLong}</label>
        </div>
        {isCoord && (
          <div className="sa-modal-section">
            <h3>{X.sectionAssign}</h3>
            <Field as="group" label={T.admin.specs}><div className="row wrap">{specs.map((s) => <label key={s.id} className="check"><input type="checkbox" checked={f.specialization_ids.includes(s.id)} onChange={() => tog('specialization_ids', s.id)} /> {s.name}</label>)}</div></Field>
            <Field as="group" label={T.admin.secretaries} hint={T.admin.secretariesNone}>
              <div className="row wrap">{secretaries.map((s) => (
                <label key={s.id} className="check"><input type="checkbox" checked={sec.includes(s.id)} onChange={() => setSec(sec.includes(s.id) ? sec.filter((x) => x !== s.id) : [...sec, s.id])} /> {s.full_name}</label>
              ))}</div>
            </Field>
          </div>
        )}
        <div className="sa-modal-actions">
          <button className="st-btn st-btn-primary" onClick={save}>{T.admin.save}</button>
          <button type="button" className="st-btn" onClick={onClose}>{X.cancel}</button>
        </div>
      </div>
    </Modal>
  )
}
