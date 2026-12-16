import { useState } from 'react'
import { post } from '../../api'
import { long, short } from '../../dates'
import { useApi } from '../../hooks'
import { Empty, Field, Icon, Loading, Modal, PageHead, ReasonBox, useAct } from '../../ui'

export default function StudentMakeups() {
  const act = useAct()
  const { data, error, reload } = useApi<any>('/me/makeups')
  const [sel, setSel] = useState<number[]>([])
  const [pick, setPick] = useState<any>(null)
  const [change, setChange] = useState<{ card: any; kind: string } | null>(null)
  if (!data) return <Loading error={error} />
  const requestable = data.cards.filter((c: any) => c.next_action === 'request')
  return (
    <div className="stack">
      <PageHead title="ההשלמות שלי" sub="רק מה שעוד צריך להשלים. סמני את החובות ושלחי בקשה אחת">
        {requestable.length > 0 && (
          <button className="btn primary" disabled={!sel.length} onClick={async () => {
            if (await act(() => post('/me/makeups/request', { debt_ids: sel }), 'הבקשה נשלחה למרכזת')) { setSel([]); reload() }
          }}>שליחת בקשה ({sel.length})</button>
        )}
      </PageHead>
      {!data.cards.length ? <Empty>אין לך השלמות פתוחות</Empty> : (
        <div className="grid2">
          {data.cards.map((c: any) => (
            <div key={c.id} className="debt-card">
              <div className="side-check">
                {c.next_action === 'request' && <input type="checkbox" checked={sel.includes(c.id)} onChange={(e) => setSel(e.target.checked ? [...sel, c.id] : sel.filter((x) => x !== c.id))} aria-label="סימון" />}
              </div>
              <div className="body stack-sm">
                <div className="row spread top">
                  <div>
                    <h3>{c.subject}</h3>
                    <div className="faint">{c.event} · {short(c.event_date)} · {c.reason}</div>
                  </div>
                  <span className={'stamp'} style={{ color: c.next_action === 'pick' ? 'var(--brick)' : c.next_action === 'assigned' ? 'var(--green)' : 'var(--ink-2)' }}>{c.status_label}</span>
                </div>
                {c.slot && <div style={{ fontSize: 19 }}><Icon name="clock" /> <b>{long(c.slot.date)}</b> בשעה <span className="num">{c.slot.time}</span></div>}
                {c.next_action === 'pick' && <button className="btn mark" onClick={() => setPick(c)}>בחירת מועד</button>}
                {c.next_action === 'assigned' && (
                  <div className="row wrap">
                    <Field label="צינתוק תזכורת">
                      <select value={c.call_pref} onChange={async (e) => { if (await act(() => post(`/me/makeups/${c.id}/call-pref`, { pref: e.target.value }), 'נשמר')) reload() }}>
                        {data.call_options.map((o: any) => <option key={o.value} value={o.value}>{o.label}</option>)}
                      </select>
                    </Field>
                    {c.change_request_pending ? <span className="tag mark">בקשת שינוי ממתינה למזכירות</span> : c.can_request_change && (
                      <>
                        <button className="btn sm" onClick={() => setChange({ card: c, kind: 'change' })}>בקשת שינוי</button>
                        <button className="btn sm ghost" onClick={() => setChange({ card: c, kind: 'cancel' })}>ביטול השיבוץ</button>
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      {pick && <PickSlot card={pick} onClose={() => { setPick(null); reload() }} />}
      {change && (
        <Modal title={change.kind === 'cancel' ? 'ביטול שיבוץ' : 'בקשת שינוי מועד'} onClose={() => setChange(null)}>
          <ReasonBox label="סיבה" sendText="שליחה למזכירות" onCancel={() => setChange(null)}
            onSend={async (t) => { if (await act(() => post(`/me/makeups/${change.card.id}/change`, { kind: change.kind, reason: t }), 'הבקשה נשלחה')) { setChange(null); reload() } }} />
        </Modal>
      )}
    </div>
  )
}

function PickSlot({ card, onClose }: { card: any; onClose: () => void }) {
  const act = useAct()
  const { data } = useApi<any[]>(`/me/makeups/${card.id}/slots`)
  return (
    <Modal title={`בחירת מועד: ${card.subject}`} onClose={onClose}>
      {!data ? <Loading /> : !data.length ? <Empty>אין כרגע מועד מתאים. נעדכן אותך כשיפורסם</Empty> : (
        <div className="stack-sm">
          {data.map((s) => (
            <button key={s.id} className="btn" style={{ width: '100%', justifyContent: 'space-between' }} onClick={async () => {
              if (await act(() => post(`/me/makeups/${card.id}/pick`, { slot_id: s.id }), s.needs_approval ? 'נשלח. היום הזה דורש אישור מרכזת' : 'נבחר. ממתין לאישור המזכירות')) onClose()
            }}>
              <span>{long(s.date)} · <span className="num">{s.time}</span></span>
              {s.needs_approval && <span className="tag mark">דורש אישור מרכזת</span>}
            </button>
          ))}
        </div>
      )}
    </Modal>
  )
}
