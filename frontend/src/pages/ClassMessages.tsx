import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { errorText, post } from '../api'
import { long } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Field, Loading, PageHead, useOnce, useToast } from '../ui'

// הודעה לכל הכיתה (U10, #449): מסך חדש בקובץ נפרד, כדי לא לגעת במסכי הצוות שעוברים עיצוב חדש.
const M = T.classMessages

export type GroupOption = { group_type: 'institution' | 'home_class' | 'specialization'; group_id: number | null; name: string; count: number }
export type Options = { groups: GroupOption[]; call_max_chars: number }
export type MessageSummary = {
  id: number; title: string; body: string | null; created_at: string; sender: string
  targets: { group_type: string; group_id: number | null; name: string }[]; picked_count: number
  total: number; seen: number; email: boolean; email_sent: number
  call: boolean; call_text: string | null; calls_planned: number; calls_sent: number; calls_failed: number
}
export type Recipient = {
  student_id: number; name: string; home_class: string | null; seen: boolean; email_status: string | null; call_status: string | null
}
export type MessageDetail = MessageSummary & { recipients: Recipient[] }

const key = (g: { group_type: string; group_id: number | null }) => `${g.group_type}:${g.group_id ?? ''}`

/** בדיקת הטופס בלקוח, לפני השרת (השרת בודק שוב). מחזירה הודעת שגיאה או null. */
export function formError(f: { title: string; call: boolean; callText: string }, max: number): string | null {
  if (!f.title.trim()) return M.errTitle
  if (f.call && !f.callText.trim()) return M.errCall
  if (f.call && f.callText.trim().length > max) return M.errCallLong(max)
  return null
}

/** טופס השליחה. studentIds – תלמידות שנבחרו מראש (הפעולה המרוכזת "שליחת הודעה לנבחרות", #448). */
export function ComposeForm({ options, studentIds = [], onSent }: { options: Options; studentIds?: number[]; onSent?: (m: MessageSummary) => void }) {
  const toast = useToast()
  const [busy, once] = useOnce()
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [email, setEmail] = useState(false)
  const [call, setCall] = useState(false)
  const [callText, setCallText] = useState('')
  const [count, setCount] = useState<{ count: number; with_phone: number } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const max = options.call_max_chars

  const targets = useMemo(
    () => options.groups.filter((g) => picked.has(key(g))).map((g) => ({ group_type: g.group_type, group_id: g.group_id })),
    [options.groups, picked],
  )
  const idsKey = studentIds.join(',')
  // "ההודעה תישלח ל-47 תלמידות": השרת סופר בלי כפילויות, לפי אותן הרשאות כמו השליחה
  useEffect(() => {
    if (!targets.length && !studentIds.length) {
      setCount(null)
      return
    }
    let live = true
    post<{ count: number; with_phone: number }>('/class-messages/preview', { targets, student_ids: studentIds })
      .then((r) => live && setCount(r))
      .catch(() => live && setCount(null))
    return () => {
      live = false
    }
  }, [targets, idsKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (g: GroupOption) =>
    setPicked((s) => {
      const n = new Set(s)
      if (n.has(key(g))) n.delete(key(g))
      else n.add(key(g))
      return n
    })

  const submit = () =>
    once(async () => {
      const e = formError({ title, call, callText }, max)
      setErr(e)
      if (e) return
      try {
        const r = await post<MessageSummary>('/class-messages', {
          title, body, targets, student_ids: studentIds, email, call, call_text: call ? callText : null,
        })
        toast(M.sent(r.total))
        setTitle('')
        setBody('')
        setCallText('')
        setPicked(new Set())
        setCall(false)
        setEmail(false)
        onSent?.(r)
      } catch (x) {
        setErr(errorText(x))
      }
    })

  const kinds = ['institution', 'home_class', 'specialization'] as const
  const nothing = !targets.length && !studentIds.length
  return (
    <form className="card stack-sm" aria-label={M.newTitle} onSubmit={(e) => { e.preventDefault(); void submit() }}>
      <h2>{M.newTitle}</h2>
      {options.groups.length > 0 && (
        <Field label={M.groups} hint={M.groupsHint} as="group">
          {kinds.map((k) => {
            const gs = options.groups.filter((g) => g.group_type === k)
            if (!gs.length) return null
            return (
              <fieldset key={k} className="row wrap">
                <legend className="faint">{M.groupKinds[k]}</legend>
                {gs.map((g) => (
                  <label key={key(g)} className="chk">
                    <input type="checkbox" checked={picked.has(key(g))} onChange={() => toggle(g)} />
                    <span>{M.groupOption(g.name, g.count)}</span>
                  </label>
                ))}
              </fieldset>
            )
          })}
        </Field>
      )}
      {studentIds.length > 0 && <div className="muted">{M.picked(studentIds.length)}</div>}
      <Field label={M.msgTitle} required>
        <input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      <Field label={M.msgBody}>
        <textarea rows={4} value={body} maxLength={2000} onChange={(e) => setBody(e.target.value)} />
      </Field>
      <Field label={M.channels} as="group">
        <div className="faint">{M.bellAlways}</div>
        <label className="chk"><input type="checkbox" checked={email} onChange={(e) => setEmail(e.target.checked)} /> <span>{M.email}</span></label>
        <label className="chk"><input type="checkbox" checked={call} onChange={(e) => setCall(e.target.checked)} /> <span>{M.call}</span></label>
      </Field>
      {call && (
        <Field label={M.callText} hint={M.callHint(max)} required>
          <textarea rows={2} value={callText} maxLength={max} onChange={(e) => setCallText(e.target.value)} />
        </Field>
      )}
      {call && <div className="faint" aria-live="polite">{M.callCount(callText.length, max)}</div>}
      <div className="note" role="status">
        {nothing ? M.pickFirst : count ? M.willSend(count.count) : T.app.loading}
        {call && count && count.count > count.with_phone && <div className="muted">{M.noPhone(count.count - count.with_phone)}</div>}
      </div>
      {err && <div className="note bad" role="alert">{err}</div>}
      <div className="row">
        <button type="submit" className="btn primary" disabled={busy || nothing || count?.count === 0}>{M.send}</button>
      </div>
    </form>
  )
}

/** שורה ב"ההודעות ששלחתי". */
export function MessageCard({ m }: { m: MessageSummary }) {
  const to = [...m.targets.map((t) => t.name), ...(m.picked_count ? [M.picked(m.picked_count)] : [])].join(', ')
  const calls = m.call ? M.calls(m.calls_sent, m.calls_planned, m.calls_failed) : ''
  return (
    <section className="card" aria-label={m.title}>
      <div className="row wrap" style={{ justifyContent: 'space-between' }}>
        <div>
          <strong>{m.title}</strong>
          <div className="muted">{long(m.created_at.slice(0, 10))} · {to}</div>
        </div>
        <span className="tag">{M.seenOf(m.seen, m.total)}</span>
      </div>
      {(calls || m.email) && <div className="faint">{[m.email && M.emails(m.email_sent), calls].filter(Boolean).join(' · ')}</div>}
      <Link className="btn" to={`/messages/${m.id}`}>{M.open}</Link>
    </section>
  )
}

export default function ClassMessages() {
  const opts = useApi<Options>('/class-messages/options')
  const list = useApi<MessageSummary[]>('/class-messages')
  return (
    <div>
      <PageHead title={M.title} sub={M.sub} />
      {opts.data ? <ComposeForm options={opts.data} onSent={() => void list.reload()} /> : <Loading error={opts.error} />}
      <h2 style={{ marginTop: 24 }}>{M.mine}</h2>
      {!list.data ? (
        <Loading error={list.error} />
      ) : list.data.length ? (
        <div className="stack">{list.data.map((m) => <MessageCard key={m.id} m={m} />)}</div>
      ) : (
        <Empty>{M.empty}</Empty>
      )}
    </div>
  )
}

/** "מי ראתה": מי שעוד לא ראתה – למעלה, ואחריה מי שראתה. */
export function RecipientsTable({ rows, title }: { rows: Recipient[]; title: string }) {
  if (!rows.length) return null
  return (
    <div className="t-wrap">
      <table className="t" aria-label={title}>
        <caption>{title} ({rows.length})</caption>
        <thead>
          <tr><th>{M.cols.name}</th><th>{M.cols.cls}</th><th>{M.cols.email}</th><th>{M.cols.call}</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.student_id}>
              <td>{r.name}</td>
              <td>{r.home_class ?? ''}</td>
              <td>{r.email_status ? M.emailStatus[r.email_status] ?? r.email_status : ''}</td>
              <td>{r.call_status ? M.callStatus[r.call_status] ?? r.call_status : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function MessageDetailView({ d }: { d: MessageDetail }) {
  const notSeen = d.recipients.filter((r) => !r.seen)
  const seen = d.recipients.filter((r) => r.seen)
  return (
    <div className="stack">
      <section className="card stack-sm">
        <strong>{d.title}</strong>
        {d.body && <div style={{ whiteSpace: 'pre-line' }}>{d.body}</div>}
        {d.call_text && <div className="faint">{M.callText}: {d.call_text}</div>}
        <div className="tag">{M.seenOf(d.seen, d.total)}</div>
        <div className="faint">{M.seenHint}</div>
      </section>
      {notSeen.length === 0 ? <div className="note">{M.allSeen}</div> : <RecipientsTable rows={notSeen} title={M.notSeen} />}
      {seen.length === 0 ? <div className="note">{M.noneSeen}</div> : <RecipientsTable rows={seen} title={M.seenList} />}
    </div>
  )
}

export function ClassMessagePage() {
  const { id } = useParams()
  const { data, error } = useApi<MessageDetail>(`/class-messages/${id}`, { every: 60000 })
  return (
    <div>
      <PageHead title={M.detailTitle} sub={data?.title}>
        <Link className="btn" to="/messages">{M.back}</Link>
      </PageHead>
      {data ? <MessageDetailView d={data} /> : <Loading error={error} />}
    </div>
  )
}
