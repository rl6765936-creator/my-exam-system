import { T } from '../texts'

/** הנתונים ששרת מחזיר לכל שורה תקינה בקליטת תלמידות (services/student_import.py) */
export type RosterData = {
  action: 'new' | 'update' | 'same'
  student: string
  home_class: string
  changes: string[]
  impact: { events_added: number; events_removed: number; clashes: number } | null
}

type Row = { line: number; data?: Partial<RosterData> }

/**
 * קליטת תלמידות (U12, #453): סיכום התצוגה המקדימה – כמה חדשות, כמה יעודכנו ומה משתנה בכל אחת,
 * כולל ההשפעה על מבחנים עתידיים כשהשיוך לכיתה או להתמחויות משתנה.
 */
export function StudentRosterSummary({ ok, errors }: { ok: Row[]; errors: number }) {
  const X = T.imports.roster
  const by = (a: RosterData['action']) => ok.filter((r) => r.data?.action === a)
  const updates = by('update')
  return (
    <div className="stack-sm" data-testid="roster-summary">
      <b>{X.summary}</b>
      <div className="row wrap">
        <span className="tag ok">{X.added} <b className="num">{by('new').length}</b></span>
        <span className="tag mark">{X.updated} <b className="num">{updates.length}</b></span>
        <span className="tag">{X.unchanged} <b className="num">{by('same').length}</b></span>
      </div>
      {errors > 0 && <div className="note bad">{X.errorsNote}</div>}
      <div className="faint">{X.emptyKeeps}</div>
      {updates.length > 0 && (
        <div className="t-wrap" style={{ maxHeight: 260 }}>
          <table className="t">
            <caption>{X.updatesTitle}</caption>
            <thead><tr><th>{T.imports.line}</th><th>{X.colStudent}</th><th>{X.colChanges}</th><th>{X.colImpact}</th></tr></thead>
            <tbody>{updates.map((r) => (
              <tr key={r.line}>
                <td className="num">{r.line}</td>
                <td>{r.data?.student}</td>
                <td>{(r.data?.changes ?? []).map((c) => X.field[c] ?? c).join(', ')}</td>
                <td>{r.data?.impact ? X.impact(r.data.impact) : X.noImpact}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
