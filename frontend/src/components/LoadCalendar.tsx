import { useEffect, useState } from 'react'
import { api } from '../api'
import { hebDate, hebDay, todayIso, WD_SHORT } from '../dates'
import { HPeriod } from './HDate'
import { dayClass, dayTitle, hasParticipants, leadingBlanks, loadMapUrl, monthOf, shiftMonth, type LoadMap, type LoadQuery } from '../loadMap'
import { T } from '../texts'

/**
 * לוח עומס צבוע לבחירת תאריך (Issue #150, E3; עסקי §5.1.1 סעיף 3). רכיב אחד ליצירה ולשינוי תאריך:
 * כל יום צבוע לפי העומס של המשתתפות, ימים שאינם ימי לימודים מסומנים ולא ניתנים לבחירה, ויום שבו
 * האירוע ייצור התנגשות מסומן. הנתונים מ-GET /conflicts/load-map.
 */
export default function LoadCalendar({ query, value, onPick }: { query: LoadQuery; value: string; onPick: (d: string) => void }) {
  const [month, setMonth] = useState(monthOf(value || todayIso()))
  const [data, setData] = useState<LoadMap | null>(null)
  const ready = hasParticipants(query)
  const url = ready ? loadMapUrl(month, query) : null

  // התאריך שנבחר מבחוץ (למשל מועד חלופי) – הלוח עובר לחודש שלו
  useEffect(() => { if (value) setMonth(monthOf(value)) }, [value])

  useEffect(() => {
    setData(null)
    if (!url) return
    let alive = true
    api<LoadMap>(url).then((r) => { if (alive) setData(r) }).catch(() => { if (alive) setData({ month, students: 0, days: [] }) })
    return () => { alive = false }
  }, [url]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="card" data-testid="load-calendar">
      <div className="row spread" style={{ marginBottom: 10 }}>
        <h3>{T.load.title}</h3>
        <div className="row">
          <button className="btn sm" aria-label={T.load.prev} onClick={() => setMonth(shiftMonth(month, -1))}>‹</button>
          <b style={{ minWidth: 110, textAlign: 'center' }}><HPeriod from={`${month}-01`} to={`${month}-01`} month /></b>
          <button className="btn sm" aria-label={T.load.next} onClick={() => setMonth(shiftMonth(month, 1))}>›</button>
        </div>
      </div>
      {!ready ? <div className="empty">{T.load.pickGroup}</div> : !data ? <div className="empty">{T.load.loading}</div> : (
        <>
          <div className="heat">
            {WD_SHORT.map((w) => <div key={w} className="hd">{w}</div>)}
            {Array.from({ length: leadingBlanks(month) }).map((_, i) => <div key={'e' + i} />)}
            {data.days.map((d) => (
              <button key={d.date} type="button" disabled={!d.school_day} title={dayTitle(d)} aria-label={`${hebDate(d.date)} (${Number(d.date.slice(8))}) – ${dayTitle(d)}`}
                className={dayClass(d, value)} onClick={() => onPick(d.date)}>
                {hebDay(d.date)} <small className="greg">{Number(d.date.slice(8))}</small>{d.school_day && d.expected === 'clash' && <span aria-hidden> !</span>}
              </button>
            ))}
          </div>
          <div className="legend" style={{ marginTop: 10, fontSize: 14 }}>
            <span><i />{T.load.legendLevels[0]}</span>
            <span><i style={{ background: 'var(--olive-soft)' }} />{T.load.legendLevels[1]}</span>
            <span><i style={{ background: 'var(--marker)' }} />{T.load.legendLevels[2]}</span>
            <span><i style={{ background: 'var(--brick)' }} />{T.load.legendLevels[3]}</span>
            <span><i style={{ background: '#d4d8cd', borderStyle: 'dashed' }} />{T.load.legendOff}</span>
            {query.type && <span><i className="x-clash-key" />{T.load.legendClash} (!)</span>}
          </div>
          <div className="faint" style={{ fontSize: 13, marginTop: 4 }}>{T.load.students(data.students)}</div>
        </>
      )}
    </div>
  )
}
