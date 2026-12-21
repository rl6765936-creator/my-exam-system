import { useId } from 'react'
import { DateInput } from '../../components/HDate'
import { short, todayIso } from '../../dates'
import { T } from '../../texts'
import '../../design-postpone.css'

const X = T.postponements

export const NOTE_MAX = 500

/** פרטי בקשת הדחייה לפי העילה (V5): סוג הפרטים מגיע מהשרת (`detail_kinds`, תווית עילה ← family_event / illness),
 *  וההערה "להוסיף למרכזת עוד משהו" פתוחה לכל עילה. */
export type PostponeForm = { simchaType: string; simchaOther: string; date: string; kinship: number; from: string; to: string; note: string }
export const emptyForm: PostponeForm = { simchaType: '', simchaOther: '', date: '', kinship: 0, from: '', to: '', note: '' }

export const kindOf = (reason: string, kinds?: Record<string, string> | null) => (kinds && kinds[reason]) || ''

export function formValid(kind: string, f: PostponeForm): boolean {
  if (f.note.trim().length > NOTE_MAX) return false
  if (kind === 'family_event') return !!f.simchaType && (f.simchaType !== 'other' || !!f.simchaOther.trim()) && !!f.date && f.kinship >= 1 && f.kinship <= 4
  if (kind === 'illness') return !!f.from && f.from <= todayIso() && (!f.to || (f.to >= f.from && f.to <= todayIso()))
  return true
}

/** מה נשלח לשרת: פרטים רק לעילה שיש לה סוג פרטים, והערה רק כשנכתבה. */
export function formPayload(kind: string, f: PostponeForm): { details?: Record<string, unknown>; note?: string } {
  const out: { details?: Record<string, unknown>; note?: string } = {}
  if (kind === 'family_event') {
    out.details = { simcha_type: f.simchaType, ...(f.simchaType === 'other' ? { simcha_other: f.simchaOther.trim() } : {}), date: f.date, kinship: f.kinship }
  } else if (kind === 'illness') {
    out.details = { from: f.from, ...(f.to ? { to: f.to } : {}) }
  }
  if (f.note.trim()) out.note = f.note.trim()
  return out
}

export function PostponeFields({ kind, form, onChange }: { kind: string; form: PostponeForm; onChange: (f: PostponeForm) => void }) {
  const kinId = useId()
  const set = (p: Partial<PostponeForm>) => onChange({ ...form, ...p })
  return (
    <>
      {kind === 'family_event' && (
        <div className="pp-details" data-testid="pp-family">
          <div className="pp-label" id={kinId + 't'}>{X.simchaType}</div>
          <div className="pp-chips" role="group" aria-labelledby={kinId + 't'}>
            {Object.entries(X.simchaTypes).map(([k, label]) => (
              <button key={k} type="button" aria-pressed={form.simchaType === k}
                className={'d-chip' + (form.simchaType === k ? ' d-chip-on' : '')} onClick={() => set({ simchaType: k })}>{label}</button>
            ))}
          </div>
          {form.simchaType === 'other' && (
            <label className="pp-free"><span>{X.simchaOther}</span>
              <input className="d-field" maxLength={100} value={form.simchaOther} onChange={(x) => set({ simchaOther: x.target.value })} /></label>
          )}
          <label className="pp-free"><span>{X.simchaDate}</span>
            <DateInput className="d-field pp-date" value={form.date} onChange={(x) => set({ date: x.target.value })} /></label>
          <div className="pp-label" id={kinId + 'k'}>{X.kinshipLabel}</div>
          <div className="pp-kin" role="group" aria-labelledby={kinId + 'k'}>
            {[1, 2, 3, 4].map((n) => (
              <button key={n} type="button" aria-pressed={form.kinship === n}
                className={'d-chip pp-kin-row' + (form.kinship === n ? ' d-chip-on' : '')} onClick={() => set({ kinship: n })}>
                <b>{X.kinship[n].name}</b><span>{X.kinship[n].examples}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {kind === 'illness' && (
        <div className="pp-details" data-testid="pp-illness">
          <div className="pp-label">{X.illHint}</div>
          <div className="pp-dates">
            <label className="pp-free"><span>{X.illFrom}</span>
              <DateInput className="d-field pp-date" max={todayIso()} value={form.from} onChange={(x) => set({ from: x.target.value })} /></label>
            <label className="pp-free"><span>{X.illTo}</span>
              <DateInput className="d-field pp-date" min={form.from || undefined} max={todayIso()} value={form.to} onChange={(x) => set({ to: x.target.value })} /></label>
          </div>
        </div>
      )}
      <label className="pp-free pp-notebox">
        <span>{X.note} <span className="pp-opt">({X.noteHint})</span></span>
        <textarea className="d-field" maxLength={NOTE_MAX} value={form.note} onChange={(x) => set({ note: x.target.value })} />
      </label>
    </>
  )
}

/** הפרטים וההערה של בקשה, בקומפקטי: למרכזת ולתלמידה ("הבקשות שלי"). בקשה ישנה בלי פרטים לא מציגה כלום. */
export function PostponeDetailsView({ details, note }: { details?: Record<string, any> | null; note?: string | null }) {
  const lines: string[] = []
  if (details?.kind === 'family_event') {
    const type = details.simcha_type === 'other' ? details.simcha_other : X.simchaTypes[details.simcha_type] ?? details.simcha_type
    const kin = X.kinship[details.kinship as number]
    lines.push(`${X.simchaShort(type, short(details.date))}`)
    if (kin) lines.push(`${kin.name} (${kin.examples})`)
  } else if (details?.kind === 'illness') {
    lines.push(X.illShort(short(details.from), details.to ? short(details.to) : null))
  }
  if (note) lines.push(X.noteShort(note))
  if (!lines.length) return null
  return <div className="faint pp-view" data-testid="pp-view">{lines.map((l, i) => <div key={i}>{l}</div>)}</div>
}
