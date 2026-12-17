import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, post } from '../../api'
import { useAuth } from '../../auth'
import { addDays, dayName, hebDate, iso, long, MONTHS, monthStart, parse, short, todayIso, WD_SHORT, WEEKDAYS, weekStart } from '../../dates'
import { useApi } from '../../hooks'
import { T } from '../../texts'
import { Empty, EV_TYPES, Field, Icon, Loading, Modal, Seg, typeIcon, useAct } from '../../ui'

type Item = { id: number | string; kind: string; type: string; type_label: string; title: string; date: string; time?: string; group?: string; group_type?: string; group_id?: number; is_new?: boolean; moved?: boolean; duration_minutes?: number; teacher_name?: string }

const KIND_COLOR: Record<string, string> = { makeup_mine: '#2d6f86', makeup_general: '#7a847c', holiday: '#7a847c' }
const color = (it: Item) => EV_TYPES[it.type]?.color || KIND_COLOR[it.kind] || '#1f5e4e'
const icon = (it: Item) => (it.kind === 'holiday' ? 'holiday' : it.kind.startsWith('makeup') ? 'makeup' : typeIcon(it.type))

export default function StudentHome() {
  const { me } = useAuth()
  const [sp, setSp] = useSearchParams()
  const { data, error } = useApi<{ items: Item[]; tabs: { key: string; label: string }[]; student: any }>('/me/events')
  const [tab, setTab] = useState('all')
  const [view, setView] = useState<'week' | 'month'>('week')
  const [anchor, setAnchor] = useState(todayIso())
  const openId = sp.get('event')
  if (!data) return <Loading error={error} />

  const items = data.items.filter((i) => tab === 'all' || i.kind !== 'event' || `${i.group_type}-${i.group_id}` === tab)
  const on = (d: string) => items.filter((i) => i.date === d).sort((a, b) => (a.time || '').localeCompare(b.time || ''))
  const t = todayIso()
  const strip = Array.from({ length: 7 }, (_, i) => addDays(t, i))
  const start = view === 'week' ? weekStart(anchor) : weekStart(monthStart(anchor))
  const days = Array.from({ length: view === 'week' ? 7 : 42 }, (_, i) => addDays(start, i))
  const move = (n: number) => {
    if (view === 'week') setAnchor(addDays(anchor, 7 * n))
    else { const d = parse(anchor); d.setMonth(d.getMonth() + n, 1); setAnchor(iso(d)) }
  }
  const open = (it: Item) => it.kind === 'event' && setSp({ event: String(it.id) })
  const newCount = data.items.filter((i) => i.is_new).length

  return (
    <div className="stack">
      <UpdatesPopup />
      <div className="row spread">
        <div>
          <h1>שלום {me?.full_name.split(' ')[0]}</h1>
          <div className="muted">{data.student.home_class} · {data.student.specializations.join(' · ')}{newCount ? <> · <span className="hl">{newCount} חדשים בלוח</span></> : null}</div>
        </div>
        <Link to="/me/makeups" className="btn mark">ההשלמות שלי</Link>
      </div>

      <section>
        <h2 style={{ marginBottom: 10 }}>השבוע הקרוב</h2>
        <div className="strip">
          {strip.map((d) => (
            <div key={d} className={'sd' + (d === t ? ' today' : '')} style={parse(d).getDay() === 6 ? { background: '#d4d8cd' } : undefined}>
              <h4><span>{d === t ? 'היום' : dayName(d)}</span><span className="num faint">{short(d)}</span></h4>
              <div className="stack-sm" style={{ marginTop: 6 }}>
                {on(d).map((it) => <Chip key={it.id} it={it} onClick={() => open(it)} />)}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="stack-sm">
        <div className="row spread no-print">
          <div className="row wrap">
            {data.tabs.map((x) => <button key={x.key} className={'btn sm' + (tab === x.key ? ' mark' : '')} onClick={() => setTab(x.key)}>{x.label}</button>)}
          </div>
          <div className="row">
            <button className="btn sm" onClick={() => move(-1)}>הקודם</button>
            <b style={{ minWidth: 150, textAlign: 'center' }}>{view === 'week' ? `${short(start)}–${short(addDays(start, 6))}` : `${MONTHS[parse(anchor).getMonth()]} ${parse(anchor).getFullYear()}`}</b>
            <button className="btn sm" onClick={() => move(1)}>הבא</button>
            <Seg value={view} onChange={setView} options={[['week', 'שבוע'], ['month', 'חודש']]} />
            <button className="btn sm" onClick={() => window.print()}><Icon name="print" /> הדפסה</button>
          </div>
        </div>
        {view === 'week' ? (
          <div className="week" style={{ gridTemplateColumns: 'repeat(7, minmax(0, 1fr))' }}>
            {days.map((d) => <div key={'h' + d} className="dh"><b>{WEEKDAYS[parse(d).getDay()]}</b><span className="num">{short(d)} · {hebDate(d)}</span></div>)}
            {days.map((d) => (
              <div key={d} className={'day' + (d === t ? ' today' : '') + (parse(d).getDay() === 6 ? ' holiday' : '')} style={{ minHeight: 220 }}>
                {on(d).map((it) => <Chip key={it.id} it={it} onClick={() => open(it)} full />)}
              </div>
            ))}
          </div>
        ) : (
          <div className="month">
            {WD_SHORT.map((w) => <div key={w} className="mh">{w}</div>)}
            {days.map((d) => (
              <div key={d} className={'md' + (parse(d).getMonth() !== parse(anchor).getMonth() ? ' out' : '')} style={parse(d).getDay() === 6 ? { background: '#d4d8cd' } : undefined}>
                <div className="dn"><span>{parse(d).getDate()}</span></div>
                {on(d).map((it) => <Chip key={it.id} it={it} onClick={() => open(it)} />)}
              </div>
            ))}
          </div>
        )}
        <div className="legend">
          {Object.entries(EV_TYPES).map(([k, v]) => <span key={k}><i style={{ background: v.color }} />{v.label}</span>)}
          <span><i style={{ background: KIND_COLOR.makeup_mine }} />מבחן השלמה שלי</span>
          <span><i style={{ background: 'var(--olive-soft)' }} />מועד השלמה כללי</span>
          <span><span className="tag mark">חדש</span> נוסף מאז שנכנסת</span>
          <span><span className="tag">הוזז</span> התאריך השתנה</span>
        </div>
      </section>
      {/* אזור החובות: התוכן נבנה במשימה 028 (#29) */}
      <section className="stack-sm" aria-labelledby="my-debts">
        <h2 id="my-debts">{T.student.debtsTitle}</h2>
        <Empty>{T.student.debtsEmpty}</Empty>
      </section>
      {openId && <EventModal id={Number(openId)} onClose={() => setSp({})} />}
    </div>
  )
}

function Chip({ it, onClick, full }: { it: Item; onClick: () => void; full?: boolean }) {
  if (it.kind === 'holiday') return <div className="tag" style={{ alignSelf: 'flex-start' }}><Icon name="holiday" /> {it.title}</div>
  if (it.kind === 'makeup_general') return <div className="slot-chip" title={it.title}><Icon name="makeup" /> מועד השלמה {it.time}</div>
  return (
    <button className="ev" style={{ ['--c' as any]: color(it), cursor: it.kind === 'event' ? 'pointer' : 'default' }} onClick={onClick}>
      <div className="ev-t"><Icon name={icon(it)} /> <span>{it.title}</span></div>
      <div className="ev-s">
        {it.time}{full && it.group ? ` · ${it.group}` : ''}
        {it.is_new && <span className="tag mark" style={{ marginRight: 4, fontSize: 12 }}>חדש</span>}
        {it.moved && <span className="tag" style={{ marginRight: 4, fontSize: 12 }}>הוזז</span>}
      </div>
    </button>
  )
}

function EventModal({ id, onClose }: { id: number; onClose: () => void }) {
  const { me } = useAuth()
  const act = useAct()
  const { data: e, error, reload } = useApi<any>(`/me/events/${id}`)
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const L: Record<string, string> = { pending: 'הבקשה ממתינה לתשובת המרכזת', approved: 'הבקשה אושרה', rejected: 'הבקשה נדחתה', cancelled: 'הבקשה בוטלה' }
  return (
    <Modal title={e ? e.title : 'טוען…'} onClose={onClose}>
      {!e ? <Loading error={error} /> : (
        <div className="stack">
          <div className="row wrap">
            <span className="tag" style={{ color: EV_TYPES[e.type]?.color, borderColor: EV_TYPES[e.type]?.color }}><Icon name={typeIcon(e.type)} /> {e.type_label}</span>
            {e.moved && <span className="tag">הוזז</span>}
          </div>
          <div style={{ fontSize: 20 }}><b>{long(e.date)}</b> · <span className="num">{e.time}</span><div className="faint">{hebDate(e.date, true)}</div></div>
          {e.duration_minutes && <div>משך: {e.duration_minutes} דקות</div>}
          {e.teacher_name && <div>מורה: {e.teacher_name}</div>}
          {e.description && <div className="note plain" style={{ whiteSpace: 'pre-line' }}>{e.description}</div>}
          {e.postpone && (
            <div style={{ borderTop: '2px solid var(--ink)', paddingTop: 12 }}>
              {e.postpone.request && e.postpone.request.status !== 'cancelled' ? (
                <div className={'note ' + (e.postpone.request.status === 'approved' ? 'ok' : e.postpone.request.status === 'rejected' ? 'bad' : '')}>
                  <b>{L[e.postpone.request.status]}</b> (עילה: {e.postpone.request.reason})
                  {e.postpone.request.decision_note && <div>{e.postpone.request.decision_note}</div>}
                  {e.postpone.request.status === 'pending' && (
                    <div style={{ marginTop: 6 }}>
                      <div>עד שתתקבל תשובה, המבחן מתקיים במועדו.</div>
                      <button className="btn sm" style={{ marginTop: 6 }} onClick={async () => { if (await act(() => post(`/me/postpone/${e.postpone.request.id}/cancel`), 'הבקשה בוטלה')) reload() }}>ביטול הבקשה</button>
                    </div>
                  )}
                </div>
              ) : e.postpone.show_button && (
                !asking ? (
                  <>
                    <button className="btn mark" disabled={!e.postpone.can_submit} onClick={() => setAsking(true)}>בקשת דחייה</button>
                    {e.postpone.deadline_passed && <div className="faint">אפשר לבקש דחייה עד יום לפני המבחן</div>}
                  </>
                ) : (
                  <div className="stack-sm">
                    <Field label="עילה">
                      <select value={reason} onChange={(x) => setReason(x.target.value)}>
                        <option value="">בחרי</option>
                        {me?.postpone_reasons.map((r) => <option key={r}>{r}</option>)}
                      </select>
                    </Field>
                    {reason === 'אחר' && <Field label="פירוט"><textarea value={text} onChange={(x) => setText(x.target.value)} /></Field>}
                    <div className="row">
                      <button className="btn primary" disabled={!reason || (reason === 'אחר' && !text.trim())} onClick={async () => {
                        const r = await act(() => post('/me/postpone', { event_id: e.id, reason, reason_text: text || null }))
                        if (r) { setAsking(false); setMsg(r.message); reload() }
                      }}>שליחה</button>
                      <button className="btn ghost" onClick={() => setAsking(false)}>ביטול</button>
                    </div>
                  </div>
                )
              )}
              {msg && <div className="note" style={{ marginTop: 8 }}>{msg}</div>}
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}

/** חלונית עדכונים בכניסה: מה השתנה מאז הפעם הקודמת. */
function UpdatesPopup() {
  const [items, setItems] = useState<any[] | null>(null)
  useEffect(() => {
    if (sessionStorage.getItem('updates_seen')) return
    api('/notifications').then((r) => {
      const unread = r.items.filter((n: any) => !n.read)
      if (unread.length) setItems(unread)
    })
  }, [])
  if (!items) return null
  const close = () => { sessionStorage.setItem('updates_seen', '1'); setItems(null) }
  return (
    <Modal title={`${items.length} עדכונים חדשים`} onClose={close}>
      <div className="stack-sm">
        {items.slice(0, 12).map((n) => (
          <div key={n.id} className="note plain"><b>{n.title}</b>{n.body && <div className="faint" style={{ whiteSpace: 'pre-line' }}>{n.body}</div>}</div>
        ))}
        <div className="row">
          <button className="btn primary" onClick={async () => { await post('/notifications/read-all'); close() }}>קיבלתי</button>
          <span className="faint">סגירה ב-X תציג את העדכונים שוב בכניסה הבאה</span>
        </div>
      </div>
    </Modal>
  )
}
