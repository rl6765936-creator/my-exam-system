// שרשרת החלפות (C2, #166): התחזית שמוצגת בשינוי תאריך שנתקל בהתנגשות. כל שרשרת: המבחנים לפי הסדר עם התאריכים
// החדשים, תחזית (מבחנים, תלמידות, מאשרות), והשלמות של מבחן קודש. השליחה יוצרת בקשת אישור אחת לכל המרכזות.
import { short } from '../dates'
import { HDate } from './HDate'
import { CHAIN_WAIT_NOTE, chainForecast, kodeshNote, type ChainOption, type ChainRequestView } from '../chain'
import { T } from '../texts'

type Props = {
  chains: ChainOption[]
  ceiling?: number
  /** כשאין שרשרת: ההסבר מהשרת (למשל "גוררת שינויים רבים מדי") */
  explanation?: string | null
  canSend: boolean
  busy?: boolean
  onSend: (c: ChainOption) => void
}

export default function ChainOptions({ chains, ceiling, explanation, canSend, busy, onSend }: Props) {
  if (!chains.length) {
    return explanation ? <div className="note" data-testid="chain-none">{explanation}</div> : null
  }
  return (
    <div className="stack-sm" data-testid="chain-options">
      <b>{T.chainOptions.alsoChain}{ceiling ? T.chainOptions.ceiling(ceiling) : ''}:</b>
      {chains.map((c, i) => (
        <div key={i} className="card flat stack-sm">
          <ol style={{ margin: 0, paddingInlineStart: 20 }}>
            {c.steps.map((s) => (
              <li key={s.event_id}>{s.title} ({s.coordinator}): <HDate d={s.from} /> ← <b><HDate d={s.to} /></b></li>
            ))}
          </ol>
          {c.kodesh_makeups.map((k) => <div key={k.event_id} className="note plain">{kodeshNote(k, short)}</div>)}
          <div className="faint">{chainForecast(c)}</div>
          <div className="row spread">
            <span className="faint">{CHAIN_WAIT_NOTE}</span>
            <button className="btn sm" disabled={!canSend || busy} onClick={() => onSend(c)}>{T.chainOptions.sendChain}</button>
          </div>
        </div>
      ))}
    </div>
  )
}

/** דף בקשת האישור של שרשרת: המבחנים לפי הסדר, ומי עוברת להשלמה של מבחן קודש. */
export function ChainSummary({ chain }: { chain: ChainRequestView }) {
  return (
    <div className="card stack-sm" data-testid="chain-summary">
      <h3>{T.chainOptions.summaryTitle}</h3>
      <ol style={{ margin: 0, paddingInlineStart: 20 }}>
        {chain.steps.map((s) => (
          <li key={s.event_id}>{s.title} ({s.coordinator}): <HDate d={s.from} /> ← <b><HDate d={s.to} /></b> · {s.students} {T.chainOptions.students}</li>
        ))}
      </ol>
      {chain.kodesh_makeups.map((k) => <div key={k.event_id} className="note plain">{kodeshNote(k, short)}</div>)}
      <div className="faint">{CHAIN_WAIT_NOTE}</div>
    </div>
  )
}
