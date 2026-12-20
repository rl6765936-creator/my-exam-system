import { useState } from 'react'
import { patch, post } from '../api'
import { OpenRequestModal } from '../components/OpenRequestModal'
import { long } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, Tabs, useAct, useToast } from '../ui'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'

const G = T.graduates

// בוגרות (G1, #164): רשימה ופרטי קשר, מעבר מרוכז, תזכורת חצי-שנתית ותעודה. כל הפעולות למזכירות בלבד (השרת בודק).
export default function Graduates() {
  const act = useAct()
  const toast = useToast()
  const [tab, setTab] = useState<'list' | 'transition' | 'reminders'>('list')
  const list = useApi<any[]>('/graduates')
  const sugg = useApi<any[]>(tab === 'transition' ? '/graduates/suggested' : null)
  const rem = useApi<any[]>(tab === 'reminders' ? '/graduates/reminders' : null)
  const [sel, setSel] = useState<number[]>([])
  const [editing, setEditing] = useState<{ id: number; phone: string; email: string } | null>(null)
  const [onBehalf, setOnBehalf] = useState<{ id: number; name: string } | null>(null)

  async function saveContact() {
    if (!editing) return
    if (await act(() => patch(`/graduates/${editing.id}`, { phone: editing.phone, email: editing.email }), G.saved)) {
      setEditing(null)
      list.reload()
    }
  }

  async function transition() {
    if (!window.confirm(G.transitionConfirm(sel.length))) return
    if (await act(() => post('/graduates/transition', { ids: sel }), G.transitioned(sel.length))) {
      setSel([])
      sugg.reload()
      list.reload()
    }
  }

  return (
    <div className="stack">
      <PageHead title={G.title} sub={G.sub} />
      <Tabs value={tab} onChange={setTab} tabs={[['list', G.tabList], ['transition', G.tabTransition], ['reminders', G.tabReminders]]} />
      {tab === 'list' && (!list.data ? <Loading error={list.error} /> : !list.data.length ? <Empty>{G.none}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>{G.colName}</th><th>{G.colNid}</th><th>{G.colClass}</th><th>{G.colPhone}</th><th>{G.colEmail}</th><th>{G.colStatus}</th><th>{G.colRemaining}</th><th>{G.colActive}</th><th>{G.colSince}</th><th /></tr></thead>
            <tbody>{list.data.map((g) => {
              const ed = editing?.id === g.id ? editing : null
              return (
                <tr key={g.id}>
                  <td>{g.full_name}</td><td className="num">{maskNationalId(g.national_id)}</td><td>{g.home_class}</td>
                  {ed ? (
                    <>
                      <td><input dir="ltr" aria-label={G.colPhone} value={ed.phone} onChange={(e) => setEditing({ ...ed, phone: e.target.value })} /></td>
                      <td><input dir="ltr" type="email" aria-label={G.colEmail} value={ed.email} onChange={(e) => setEditing({ ...ed, email: e.target.value })} /></td>
                    </>
                  ) : (
                    <>
                      <td className="num">{g.phone || <span className="faint">{G.noContact}</span>}</td>
                      <td dir="ltr">{g.email || <span className="faint">{G.noContact}</span>}</td>
                    </>
                  )}
                  <td>
                    <span className={'tag ' + (g.grad_status === 'got_cert' ? 'ok' : g.grad_status === 'waiting_cert' ? 'mark' : '')}>{g.grad_status_label}</span>
                    {g.grad_cert_date && <div className="faint">{G.certOn(long(g.grad_cert_date))}</div>}
                  </td>
                  <td className="num">{g.remaining}</td><td className="num">{g.active_requests}</td><td>{g.grad_since && long(g.grad_since)}</td>
                  <td className="row">
                    {ed ? (
                      <>
                        <button className="btn sm primary" onClick={saveContact}>{G.save}</button>
                        <button className="btn sm" onClick={() => setEditing(null)}>{G.cancel}</button>
                      </>
                    ) : (
                      <button className="btn sm" onClick={() => setEditing({ id: g.id, phone: g.phone || '', email: g.email || '' })}>{G.edit}</button>
                    )}
                    {g.remaining > 0 && <button className="btn sm" onClick={() => setOnBehalf({ id: g.id, name: g.full_name })}>{G.openRequest}</button>}
                    {g.grad_status === 'waiting_cert' && <button className="btn sm primary" onClick={async () => { if (await act(() => post(`/graduates/${g.id}/certificate`), G.gotCertToast)) list.reload() }}>{G.gotCert}</button>}
                  </td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
      ))}
      {tab === 'transition' && (!sugg.data ? <Loading error={sugg.error} /> : (
        <>
          <div className="row">
            <span className="muted">{G.transitionHint}</span>
            <span className="grow" />
            <button className="btn primary" disabled={!sel.length} onClick={transition}>{G.transitionBtn(sel.length)}</button>
          </div>
          {!sugg.data.length ? <Empty>{G.noneToTransition}</Empty> : (
            <div className="t-wrap">
              <table className="t">
                <thead><tr><th><input type="checkbox" aria-label={G.tabTransition} checked={sel.length === sugg.data.length} onChange={(e) => setSel(e.target.checked ? sugg.data!.map((s) => s.id) : [])} /></th><th>{G.colName}</th><th>{G.colClass}</th><th>{G.colYear}</th><th>{G.colRemaining}</th><th>{G.colActive}</th></tr></thead>
                <tbody>{sugg.data.map((s) => (
                  <tr key={s.id}>
                    <td><input type="checkbox" aria-label={s.full_name} checked={sel.includes(s.id)} onChange={(e) => setSel(e.target.checked ? [...sel, s.id] : sel.filter((x) => x !== s.id))} /></td>
                    <td>{s.full_name}</td><td>{s.home_class}</td><td className="num">{s.graduation_year}</td><td className="num">{s.remaining}</td><td className="num">{s.active_requests}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      ))}
      {tab === 'reminders' && (!rem.data ? <Loading error={rem.error} /> : !rem.data.length ? <Empty>{G.remindersEmpty}</Empty> : rem.data.map((r) => (
        <div key={r.id} className="card stack-sm">
          <div className="row spread">
            <h3>{G.reminderFor(long(r.date))}</h3>
            {r.status === 'prepared'
              ? <button className="btn primary" onClick={async () => { const res = await act(() => post<{ sent: number }>(`/graduates/reminders/${r.id}/send-now`)); if (res) { toast(G.sentToast(res.sent)); rem.reload() } }}>{G.sendNow}</button>
              : <span className="tag ok">{G.sent}</span>}
          </div>
          {r.status === 'prepared' && <span className="faint">{G.reminderHint}</span>}
          {r.recipients.map((x: any) => (
            <label key={x.id} className="check" style={{ display: 'flex', opacity: x.removed ? 0.5 : 1 }}>
              <input type="checkbox" checked={!x.removed} disabled={r.status !== 'prepared'} onChange={async () => { await act(() => post(`/graduates/reminders/recipients/${x.id}/toggle`)); rem.reload() }} />
              {x.student} <span className="faint">{G.debts(x.remaining)}</span>
            </label>
          ))}
        </div>
      )))}
      {onBehalf && <OpenRequestModal student={onBehalf} graduate onClose={() => { setOnBehalf(null); list.reload() }} />}
    </div>
  )
}
