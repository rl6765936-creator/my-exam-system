import { useState } from 'react'
import { post, put } from '../api'
import { useApi } from '../hooks'
import { Field, Loading, Modal, PageHead, Tabs, useAct } from '../ui'

const ROLES: [string, string][] = [['coordinator', 'מרכזת'], ['secretary', 'מזכירה'], ['super_secretary', 'מזכירת-על'], ['management', 'הנהלה']]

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
      <PageHead title="ניהול המערכת" sub="משתמשות, תפקידים והרשאות, מקצועות והתמחויות. כל שינוי נרשם בהיסטוריה והמשתמשת מקבלת הודעה">
        {tab === 'users' && <button className="btn primary" onClick={() => setEdit({ roles: ['coordinator'], perms: [], specialization_ids: [] })}>משתמשת חדשה</button>}
      </PageHead>
      <Tabs value={tab} onChange={setTab} tabs={[['users', 'משתמשות'], ['subjects', 'מקצועות'], ['specs', 'התמחויות']]} />
      {tab === 'users' && (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>שם</th><th>משתמשת</th><th>תפקידים</th><th>מקצועות</th><th>מצב</th><th /></tr></thead>
            <tbody>{users.data.map((u) => (
              <tr key={u.id} style={!u.active ? { opacity: 0.5 } : undefined}>
                <td><b>{u.full_name}</b><div className="faint num">{u.phone}</div></td>
                <td className="num">{u.username}</td>
                <td>{u.roles.map((r: string) => <span key={r} className="tag" style={{ marginLeft: 4 }}>{ROLES.find((x) => x[0] === r)?.[1] || r}</span>)}{u.perms.includes('kodesh') && <span className="tag mark">כיתות אם וכל המוסד</span>}</td>
                <td className="faint">{u.subjects.join(', ')}</td>
                <td>{u.active ? 'פעילה' : 'מושבתת'}</td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <button className="btn sm" onClick={() => setEdit(u)}>עריכה</button>{' '}
                  {u.active && <button className="btn sm ghost" onClick={async () => { if (await act(() => post(`/admin/users/${u.id}/deactivate`), 'הושבתה')) users.reload() }}>השבתה</button>}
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
              <thead><tr><th>מקצוע</th><th>התמחות</th><th>מרכזת אחראית</th><th /></tr></thead>
              <tbody>{base.data.subjects.map((s: any) => (
                <tr key={s.id}>
                  <td>{s.name}{s.is_kodesh && <span className="tag" style={{ marginRight: 6 }}>קודש</span>}</td>
                  <td>{base.data.specializations.find((x: any) => x.id === s.specialization_id)?.name || '—'}</td>
                  <td>{s.coordinator || <span className="tag bad">ללא מרכזת</span>}</td>
                  <td><button className="btn sm" onClick={() => setTransfer(s)}>{s.coordinator_id ? 'העברה למרכזת אחרת' : 'שיוך מרכזת'}</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <div className="card row wrap">
            <b>מקצוע חדש:</b>
            <input type="text" placeholder="שם" value={newSub.name} onChange={(e) => setNewSub({ ...newSub, name: e.target.value })} />
            <select value={newSub.specialization_id} onChange={(e) => setNewSub({ ...newSub, specialization_id: e.target.value })}><option value="">ללא התמחות</option>{base.data.specializations.map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
            <label className="check"><input type="checkbox" checked={newSub.is_kodesh} onChange={(e) => setNewSub({ ...newSub, is_kodesh: e.target.checked })} /> מקצוע קודש</label>
            <button className="btn primary" disabled={!newSub.name.trim()} onClick={async () => { if (await act(() => post('/admin/subjects', { ...newSub, specialization_id: newSub.specialization_id ? Number(newSub.specialization_id) : null }), 'נוסף')) { setNewSub({ name: '', specialization_id: '', is_kodesh: false }); base.reload() } }}>הוספה</button>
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
            <b>התמחות חדשה:</b>
            <input type="text" placeholder="שם" value={newSpec.name} onChange={(e) => setNewSpec({ ...newSpec, name: e.target.value })} />
            <input type="color" value={newSpec.color} onChange={(e) => setNewSpec({ ...newSpec, color: e.target.value })} />
            <button className="btn primary" disabled={!newSpec.name.trim()} onClick={async () => { if (await act(() => post('/admin/specializations', newSpec), 'נוספה')) { setNewSpec({ name: '', color: '#2f7d6d' }); base.reload() } }}>הוספה</button>
          </div>
        </>
      )}
      {edit && <UserForm u={edit} specs={base.data.specializations} onClose={() => { setEdit(null); users.reload() }} />}
      {transfer && (
        <Modal title={`העברת ${transfer.name}`} onClose={() => setTransfer(null)}>
          <div className="stack">
            <div className="note">אירועים, בקשות ממתינות וחובות עוברים למרכזת החדשה. טיוטות נשארות אצל הקודמת.</div>
            <Field label="מרכזת חדשה">
              <select id="to" defaultValue="">
                <option value="">בחרי</option>
                {users.data.filter((u) => u.roles.includes('coordinator') && u.active && u.id !== transfer.coordinator_id).map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
              </select>
            </Field>
            <button className="btn primary" onClick={async () => {
              const to = Number((document.getElementById('to') as HTMLSelectElement).value)
              if (to && await act(() => post(`/admin/subjects/${transfer.id}/transfer`, { to_user_id: to }), 'המקצוע הועבר')) { setTransfer(null); base.reload(); users.reload() }
            }}>העברה</button>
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
    <Modal title={u.id ? `עריכה: ${u.full_name}` : 'משתמשת חדשה'} onClose={onClose}>
      <div className="stack">
        <div className="form-grid">
          <Field label="שם מלא"><input type="text" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
          <Field label="שם משתמשת"><input type="text" value={f.username} disabled={!!u.id} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
          <Field label="טלפון"><input type="text" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
          <Field label="מייל"><input type="text" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
          <Field label={u.id ? 'סיסמה חדשה (לא חובה)' : 'סיסמה ראשונית'} className="full"><input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
        </div>
        <Field label="תפקידים"><div className="row wrap">{ROLES.map(([k, l]) => <label key={k} className="check"><input type="checkbox" checked={f.roles.includes(k)} onChange={() => tog('roles', k)} /> {l}</label>)}</div></Field>
        <label className="check"><input type="checkbox" checked={f.perms.includes('kodesh')} onChange={() => tog('perms', 'kodesh')} /> הרשאה לאירועי כיתות אם וכל המוסד</label>
        {f.roles.includes('coordinator') && (
          <Field label="התמחויות באחריותה"><div className="row wrap">{specs.map((s) => <label key={s.id} className="check"><input type="checkbox" checked={f.specialization_ids.includes(s.id)} onChange={() => tog('specialization_ids', s.id)} /> {s.name}</label>)}</div></Field>
        )}
        <button className="btn primary" onClick={async () => { if (await act(() => (u.id ? put(`/admin/users/${u.id}`, f) : post('/admin/users', f)), 'נשמר')) onClose() }}>שמירה</button>
      </div>
    </Modal>
  )
}
