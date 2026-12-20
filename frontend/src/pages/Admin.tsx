import { useState } from 'react'
import { post, put } from '../api'
import { useApi } from '../hooks'
import { Field, Loading, Modal, PageHead, Tabs, useAct } from '../ui'
import { T } from '../texts'

const ROLES: [string, string][] = [['coordinator', T.admin.roleCoordinator], ['secretary', T.admin.roleSecretary], ['super_role', T.admin.roleSuper]]

export default function Admin() {
  const [tab, setTab] = useState<'users' | 'subjects' | 'specs'>('users')
  const users = useApi<any[]>('/admin/users')
  const base = useApi<any>('/basedata')
  const [edit, setEdit] = useState<any>(null)
  const act = useAct()
  const [transfer, setTransfer] = useState<any>(null)
  const [newSub, setNewSub] = useState({ name: '', specialization_id: '', is_kodesh: false })
  const [newSpec, setNewSpec] = useState({ name: '', color: '#2f7d6d' })
  if (!users.data || !base.data) return <Loading error={users.error || base.error} />
  return (
    <div className="stack">
      <PageHead title={T.admin.title} sub={T.admin.sub}>
        {tab === 'users' && <button className="btn primary" onClick={() => setEdit({ roles: ['coordinator'], perms: [], specialization_ids: [] })}>{T.admin.newUser}</button>}
      </PageHead>
      <Tabs value={tab} onChange={setTab} tabs={[['users', T.admin.tabUsers], ['subjects', T.admin.tabSubjects], ['specs', T.admin.tabSpecs]]} />
      {tab === 'users' && (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>{T.admin.colName}</th><th>{T.admin.colUser}</th><th>{T.admin.colRoles}</th><th>{T.admin.colSubjects}</th><th>{T.admin.colState}</th><th /></tr></thead>
            <tbody>{users.data.map((u) => (
              <tr key={u.id} className={!u.active ? 'dimmed' : undefined}>
                <td><b>{u.full_name}</b><div className="faint num">{u.phone}</div></td>
                <td className="num">{u.username}</td>
                <td>{u.roles.map((r: string) => <span key={r} className="tag" style={{ marginLeft: 4 }}>{ROLES.find((x) => x[0] === r)?.[1] || r}</span>)}{u.perms.includes('kodesh') && <span className="tag mark">{T.admin.kodeshPerm}</span>}</td>
                <td className="faint">{u.subjects.join(', ')}</td>
                <td>{u.active ? T.admin.active : T.admin.inactive}</td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <button className="btn sm" onClick={() => setEdit(u)}>{T.admin.edit}</button>{' '}
                  {u.active && <button className="btn sm ghost" onClick={async () => { if (await act(() => post(`/admin/users/${u.id}/deactivate`), T.admin.deactivated)) users.reload() }}>{T.admin.deactivate}</button>}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {tab === 'subjects' && (
        <>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>{T.admin.colSubject}</th><th>{T.admin.colSpec}</th><th>{T.admin.colCoordinator}</th><th /></tr></thead>
              <tbody>{base.data.subjects.map((s: any) => (
                <tr key={s.id}>
                  <td>{s.name}{s.is_kodesh && <span className="tag" style={{ marginRight: 6 }}>{T.admin.kodesh}</span>}</td>
                  <td>{base.data.specializations.find((x: any) => x.id === s.specialization_id)?.name || '—'}</td>
                  <td>{s.coordinator || <span className="tag bad">{T.admin.noCoordinator}</span>}</td>
                  <td><button className="btn sm" onClick={() => setTransfer(s)}>{s.coordinator_id ? T.admin.transferTo : T.admin.assignCoordinator}</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <div className="card row wrap">
            <b>{T.admin.newSubject}</b>
            <input type="text" aria-label={T.admin.subjectName} placeholder={T.admin.name} value={newSub.name} onChange={(e) => setNewSub({ ...newSub, name: e.target.value })} />
            <select aria-label={T.admin.colSpec} value={newSub.specialization_id} onChange={(e) => setNewSub({ ...newSub, specialization_id: e.target.value })}><option value="">{T.admin.noSpec}</option>{base.data.specializations.map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
            <label className="check"><input type="checkbox" checked={newSub.is_kodesh} onChange={(e) => setNewSub({ ...newSub, is_kodesh: e.target.checked })} /> {T.admin.kodeshSubject}</label>
            <button className="btn primary" disabled={!newSub.name.trim()} onClick={async () => { if (await act(() => post('/admin/subjects', { ...newSub, specialization_id: newSub.specialization_id ? Number(newSub.specialization_id) : null }), T.admin.added)) { setNewSub({ name: '', specialization_id: '', is_kodesh: false }); base.reload() } }}>{T.admin.add}</button>
          </div>
        </>
      )}
      {tab === 'specs' && (
        <>
          <div className="grid3">
            {base.data.specializations.map((s: any) => (
              <div key={s.id} className="card row" style={{ borderRightWidth: 10, borderRightColor: s.color }}><b className="grow">{s.name}</b><span className="num faint">{s.color}</span></div>
            ))}
          </div>
          <div className="card row wrap">
            <b>{T.admin.newSpec}</b>
            <input type="text" aria-label={T.admin.specName} placeholder={T.admin.name} value={newSpec.name} onChange={(e) => setNewSpec({ ...newSpec, name: e.target.value })} />
            <input type="color" aria-label={T.admin.specColor} value={newSpec.color} onChange={(e) => setNewSpec({ ...newSpec, color: e.target.value })} />
            <button className="btn primary" disabled={!newSpec.name.trim()} onClick={async () => { if (await act(() => post('/admin/specializations', newSpec), T.admin.addedFem)) { setNewSpec({ name: '', color: '#2f7d6d' }); base.reload() } }}>{T.admin.add}</button>
          </div>
        </>
      )}
      {edit && <UserForm u={edit} specs={base.data.specializations} onClose={() => { setEdit(null); users.reload() }} />}
      {transfer && (
        <Modal title={T.admin.transferTitle(transfer.name)} onClose={() => setTransfer(null)}>
          <div className="stack">
            <div className="note">{T.admin.transferNote}</div>
            <Field label={T.admin.newCoordinator}>
              <select id="to" defaultValue="">
                <option value="">{T.admin.choose}</option>
                {users.data.filter((u) => u.roles.includes('coordinator') && u.active && u.id !== transfer.coordinator_id).map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
              </select>
            </Field>
            <button className="btn primary" onClick={async () => {
              const to = Number((document.getElementById('to') as HTMLSelectElement).value)
              if (to && await act(() => post(`/admin/subjects/${transfer.id}/transfer`, { to_user_id: to }), T.admin.transferred)) { setTransfer(null); base.reload(); users.reload() }
            }}>{T.admin.transfer}</button>
          </div>
        </Modal>
      )}
    </div>
  )
}

function UserForm({ u, specs, onClose }: { u: any; specs: any[]; onClose: () => void }) {
  const act = useAct()
  const [f, setF] = useState({ username: u.username || '', full_name: u.full_name || '', password: '', roles: u.roles as string[], perms: u.perms as string[], phone: u.phone || '', email: u.email || '', specialization_ids: u.specialization_ids as number[] })
  const tog = (k: 'roles' | 'perms' | 'specialization_ids', v: any) => setF({ ...f, [k]: (f[k] as any[]).includes(v) ? (f[k] as any[]).filter((x) => x !== v) : [...(f[k] as any[]), v] })
  return (
    <Modal title={u.id ? T.admin.editTitle(u.full_name) : T.admin.newUser} onClose={onClose}>
      <div className="stack">
        <div className="form-grid">
          <Field label={T.admin.fullName}><input type="text" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
          <Field label={T.admin.username}><input type="text" value={f.username} disabled={!!u.id} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
          <Field label={T.admin.phone}><input type="text" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
          <Field label={T.admin.email}><input type="text" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
          <Field label={u.id ? T.admin.newPassword : T.admin.initialPassword} className="full"><input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
        </div>
        <Field as="group" label={T.admin.roles}><div className="row wrap">{ROLES.map(([k, l]) => <label key={k} className="check"><input type="checkbox" checked={f.roles.includes(k)} onChange={() => tog('roles', k)} /> {l}</label>)}</div></Field>
        <label className="check"><input type="checkbox" checked={f.perms.includes('kodesh')} onChange={() => tog('perms', 'kodesh')} /> {T.admin.kodeshPermLong}</label>
        {f.roles.includes('coordinator') && (
          <Field as="group" label={T.admin.specs}><div className="row wrap">{specs.map((s) => <label key={s.id} className="check"><input type="checkbox" checked={f.specialization_ids.includes(s.id)} onChange={() => tog('specialization_ids', s.id)} /> {s.name}</label>)}</div></Field>
        )}
        <button className="btn primary" onClick={async () => { if (await act(() => (u.id ? put(`/admin/users/${u.id}`, f) : post('/admin/users', f)), T.admin.saved)) onClose() }}>{T.admin.save}</button>
      </div>
    </Modal>
  )
}
