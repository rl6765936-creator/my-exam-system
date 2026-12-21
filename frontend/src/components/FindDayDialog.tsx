import { useId, useState } from 'react'
import { errorText, post } from '../api'
import { hebDate, long } from '../dates'
import { T } from '../texts'
import { Field, Modal, Seg } from '../ui'
import { DateInput, HDate, HPeriod } from './HDate'

/**
 * "מצאי לי יום" בטופס יצירת המבחן, בלי בינה מלאכותית (U4, Issue #409; החלטות 1542–1546).
 * הקבוצה, המקצוע, הסוג והימים החסומים מגיעים מהטופס (`form`); בחלונית בוחרים טווח, ימים שלא מתאימים
 * וחלק היום. השרת (POST /conflicts/find-day) מחזיר עד שלושה ימים בלי התנגשות, עם עומס והסבר בקודים,
 * ו"בחרי את היום" ממלא את התאריך (ואת השעה, אם נבחר חלק יום) בטופס. היצירה עצמה לא משתנה.
 */

export type FindDayForm = {
  type: string
  subject_id: number | null
  group_type: string
  group_id: number | null
  exclude_ids: number[]
  add_ids: number[]
  on_behalf_of: number | null
  blocked_before: number | null
  blocked_after: number | null
  duration_minutes: number | null
  exclude_event_id: number | null
}

type Period = keyof typeof T.findDay.periods
type Part = keyof typeof T.findDay.parts
type Weekday = keyof typeof T.findDay.weekdays

export type FoundDay = { date: string; load: number; level: number; events: number; week_exams: number; reasons: string[] }
export type FindDayResult = {
  start: string; end: string; students: number; days: FoundDay[]; no_day: boolean; time: string | null
  next_period: { start: string; end: string; date: string } | null
}

const PERIODS = Object.keys(T.findDay.periods) as Period[]
const PARTS = Object.keys(T.findDay.parts) as Part[]
const WEEKDAYS = Object.keys(T.findDay.weekdays) as Weekday[]

export function FindDayDialog({ form, onPick, onClose }: {
  form: FindDayForm
  onPick: (date: string, time: string | null) => void
  onClose: () => void
}) {
  const F = T.findDay
  const resultsId = useId()
  const [period, setPeriod] = useState<Period>('two_weeks')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [skip, setSkip] = useState<Weekday[]>([])
  const [part, setPart] = useState<Part>('any')
  const [hours, setHours] = useState(form.duration_minutes ? String(form.duration_minutes / 60) : '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<FindDayResult | null>(null)

  const customMissing = period === 'custom' && (!start || !end)

  const search = async (override?: { start: string; end: string }) => {
    setBusy(true)
    setError(null)
    const h = Number(hours)
    const body = {
      ...form,
      duration_minutes: hours !== '' && h > 0 ? Math.round(h * 60) : null,
      period: override ? 'custom' : period,
      start: override ? override.start : period === 'custom' ? start : null,
      end: override ? override.end : period === 'custom' ? end : null,
      skip_weekdays: skip,
      part_of_day: part,
    }
    try {
      setResult(await post<FindDayResult>('/conflicts/find-day', body))
      if (override) { setPeriod('custom'); setStart(override.start); setEnd(override.end) }
    } catch (x) {
      setResult(null)
      setError(errorText(x) || F.error)
    } finally {
      setBusy(false)
    }
  }

  const toggle = (w: Weekday) => setSkip((s) => (s.includes(w) ? s.filter((x) => x !== w) : [...s, w]))

  return (
    <Modal title={F.title} onClose={onClose} wide>
      <div className="stack">
        <div className="faint">{F.fromForm}</div>
        <Field label={F.period} as="group">
          <Seg<Period> value={period} onChange={setPeriod} options={PERIODS.map((p) => [p, F.periods[p]])} />
        </Field>
        {period === 'custom' && (
          <div className="row wrap">
            <Field label={F.from}><DateInput value={start} onChange={(e) => setStart(e.target.value)} /></Field>
            <Field label={F.to}><DateInput value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} /></Field>
          </div>
        )}
        <Field label={F.skip} as="group">
          <div className="row wrap">
            {WEEKDAYS.map((w) => (
              <label key={w} className="check"><input type="checkbox" checked={skip.includes(w)} onChange={() => toggle(w)} /> {F.weekdays[w]}</label>
            ))}
          </div>
        </Field>
        <Field label={F.part} as="group">
          <Seg<Part> value={part} onChange={setPart} options={PARTS.map((p) => [p, F.parts[p]])} />
        </Field>
        <Field label={F.duration}>
          <input type="number" min={0.25} step={0.25} value={hours} onChange={(e) => setHours(e.target.value)} style={{ width: 100 }} />
        </Field>
        <div className="row">
          <button type="button" className="btn primary" disabled={busy || customMissing} onClick={() => search()}
            aria-describedby={resultsId}>{busy ? F.searching : F.search}</button>
        </div>

        <div id={resultsId} role="status" aria-live="polite" className="stack-sm">
          {error && <div className="note bad">{error}</div>}
          {result && !result.no_day && <b>{F.found(result.days.length)}</b>}
          {result?.no_day && (
            <div className="note">
              <b>{F.none}</b>
              {result.next_period ? (
                <div className="row wrap" style={{ marginTop: 6 }}>
                  <span>{F.nextPeriod} <HPeriod from={result.next_period.start} to={result.next_period.end} /></span>
                  <button type="button" className="btn sm" disabled={busy}
                    onClick={() => result.next_period && search({ start: result.next_period.start, end: result.next_period.end })}>
                    {F.searchNext}
                  </button>
                </div>
              ) : <div>{F.noneAtAll}</div>}
            </div>
          )}
        </div>

        {result && result.days.length > 0 && (
          <ul className="stack-sm" aria-label={F.results} style={{ listStyle: 'none', padding: 0, margin: 0 }}>
            {result.days.map((d) => (
              <li key={d.date} className="card" data-testid="find-day-card">
                <article aria-label={`${hebDate(d.date, true)}, ${long(d.date)}`}>
                  <h3 style={{ margin: 0 }}><HDate d={d.date} long />{result.time && <span className="faint"> · {F.atTime(result.time)}</span>}</h3>
                  <div className="row wrap" style={{ marginTop: 4 }}>
                    <span className="tag ok">{F.noClash}</span>
                    <span className="tag">{F.level[d.level] ?? F.level[3]}</span>
                  </div>
                  <ul style={{ margin: '6px 0' }}>
                    {d.reasons.map((r) => F.reasons[r] && <li key={r}>{F.reasons[r]}</li>)}
                    {d.events > 0 && <li>{F.events(d.events)}</li>}
                    {d.week_exams > 0 && <li>{F.weekExams(d.week_exams)}</li>}
                  </ul>
                  <button type="button" className="btn primary sm" aria-label={F.pickAria(`${hebDate(d.date, true)}, ${long(d.date)}`)}
                    onClick={() => onPick(d.date, result.time)}>{F.pick}</button>
                </article>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  )
}
