import { dayName } from '../dates'
import { HDate } from './HDate'
import { T } from '../texts'
import { Icon } from '../ui'

/** ממצא אחד מתצוגת ההתנגשות של השרת (services/create_flow.findings_view). */
export type Finding = {
  kind: 'clash' | 'load' | string; subkind: string; subkind_label: string; event_id: number | null; title: string; date: string
  type?: string; group: string; count: number; my_student_names: string[]; approver_name: string | null
  owner_name?: string | null; own_event?: boolean; needs_approval_from_me?: boolean
}
export type Alternative = { date: string; level: number; load: number }
/** תצוגת ההתנגשות (POST /conflicts/check, ותשובת POST /events כשהאירוע לא נשמר). */
export type Analysis = {
  status?: 'free' | 'load' | 'clash'; findings: Finding[]; has_clash: boolean; load_only?: boolean
  needs_approval_from: string[]; approver_ids?: number[]; alternatives: Alternative[]; no_alternative?: boolean
}

/** פרטי ההתנגשות (עסקי §8.1): אילו אירועים, תאריכים, קבוצות, כמה תלמידות, שמות רק של התלמידות שלה, סוג ומי מאשרת. */
export function FindingList({ findings }: { findings: Finding[] }) {
  return (
    <div className="stack-sm">
      {findings.map((x, i) => (
        <div key={i} className={'note ' + (x.kind === 'clash' ? 'bad' : '')} style={{ padding: '8px 12px' }} data-testid="finding">
          <div className="row spread top">
            <b>{x.kind === 'clash' ? x.subkind_label : T.clash.loadDay}{x.title ? `: ${x.title}` : ''}</b>
            {x.date && <span className="num">{dayName(x.date)} <HDate d={x.date} /></span>}
          </div>
          <div className="faint" style={{ color: 'var(--ink-2)' }}>
            {x.group && <>{x.group} · </>}<span className="num">{x.count}</span> {T.clash.shared}
            {x.kind === 'clash' && x.approver_name && <> · {x.own_event ? T.clash.ownEvent(x.approver_name) : T.clash.approver(x.approver_name)}</>}
          </div>
          {x.my_student_names?.length > 0 && <div style={{ fontSize: 15 }}>{T.clash.myStudents} {x.my_student_names.join(', ')}</div>}
        </div>
      ))}
    </div>
  )
}

/** המועדים החלופיים, או "אין תאריך פנוי בטווח". */
export function Alternatives({ a, onPick }: { a: Analysis; onPick: (d: string) => void }) {
  if (!a.has_clash) return null
  if (!a.alternatives?.length) return <div className="note" data-testid="no-alternative">{T.clash.noAlternative}</div>
  return (
    <div>
      <b>{T.clash.alternatives}</b>
      <div className="row wrap" style={{ marginTop: 6 }}>
        {a.alternatives.map((x) => (
          <button key={x.date} type="button" className="btn sm" onClick={() => onPick(x.date)}>
            {dayName(x.date)} <HDate d={x.date} /> <span className={`tag ${x.level ? 'mark' : 'ok'}`}>{T.load.legendLevels[x.level]}</span>
          </button>
        ))}
      </div>
      <div className="faint" style={{ fontSize: 13 }}>{T.clash.pickAlt}</div>
    </div>
  )
}

/**
 * מה עושים כשהבדיקה לא שמרה: עומס – "לפרסם בכל זאת"; התנגשות – הפרטים, החלופות, ושליחת בקשת אישור
 * (send_request – נקודת החיבור לבקשות האישור של #154 E4). התנגשות רק עם אירוע שלה – "אישור במקום ופרסום".
 */
export function ClashPanel({ a, urgent, setUrgent, busy, onPick, onSend, onConfirmLoad, onDraft, onBack }: {
  a: Analysis; urgent: boolean; setUrgent: (v: boolean) => void; busy: boolean; onPick?: (d: string) => void
  onSend: () => void; onConfirmLoad: () => void; onDraft?: () => void; onBack: () => void
}) {
  const loadOnly = !a.has_clash
  return (
    <div className="stack" style={{ borderTop: '3px solid var(--ink)', paddingTop: 14 }} data-testid="clash-panel">
      <h2><Icon name="exception" /> {loadOnly ? T.clash.titleLoad : T.clash.titleClash}</h2>
      <FindingList findings={a.findings} />
      {onPick && <Alternatives a={a} onPick={onPick} />}
      <div className="row wrap">
        {loadOnly ? (
          <button className="btn primary" disabled={busy} onClick={onConfirmLoad}>{T.clash.publishAnyway}</button>
        ) : (
          <>
            <button className="btn primary" disabled={busy} onClick={onSend}>
              {a.needs_approval_from.length ? T.clash.sendRequest(a.needs_approval_from) : T.clash.approveOwn}
            </button>
            {a.needs_approval_from.length > 0 && (
              <label className="check"><input type="checkbox" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} /> {T.clash.urgent}</label>
            )}
          </>
        )}
        {onDraft && <button className="btn" disabled={busy} onClick={onDraft}>{T.clash.saveDraft}</button>}
        <button className="btn ghost" onClick={onBack}>{T.clash.back}</button>
      </div>
    </div>
  )
}

/** שורת המצב מתחת לתאריך: מה יקרה אם תשמרי עכשיו (POST /conflicts/check). */
export function CheckStatus({ a, checking }: { a: Analysis | null; checking: boolean }) {
  if (checking) return <div className="faint" data-testid="check-status">{T.clash.checking}</div>
  if (!a) return null
  const s = a.status ?? (a.has_clash ? 'clash' : a.findings?.length ? 'load' : 'free')
  const cls = s === 'clash' ? 'note bad' : s === 'load' ? 'note' : 'note plain'
  return <div className={cls} data-testid="check-status" style={{ padding: '6px 12px' }}>{T.clash[s]}</div>
}
