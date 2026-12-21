// לשונית "היסטוריה" בדף האירוע (E6, #155; עסקי §8.6): כל השינויים לפי זמן, עם מי, מתי, קודם וחדש, סיבה,
// מאשרת ומי הקלידה. השדות מגיעים מהשרת כבר בעברית קריאה (changes, services/history_view.py).
import { Fragment } from 'react'
import '../design-staff-events.css'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { StaffPager, usePaged } from '../components/StaffUI'
import { Empty, Loading } from '../ui'
import { T } from '../texts'

export type HistoryChange = { field: string; label: string; old: string | null; new: string | null }
export type HistoryEntry = {
  id: number; action: string; at: string; actor: string; typed_by: string | null; approver: string | null
  reason: string | null; changes?: HistoryChange[]; old?: unknown; new?: unknown
}

export function auditPath(entity: string, id: number) {
  return `/audit?entity=${encodeURIComponent(entity)}&entity_id=${id}`
}

export function History({ id, path, entity = 'event' }: { id: number; path?: string; entity?: string }) {
  const { data, error } = useApi<HistoryEntry[]>(path || auditPath(entity, id))
  const { pageItems, pager } = usePaged(data ?? [])
  if (!data) return <Loading error={error} />
  if (!data.length) return <Empty>{T.history.empty}</Empty>
  const C = T.history.cols
  return (
    <div>
      <table className="st-table">
        <thead><tr><th>{C.at}</th><th>{C.action}</th><th>{C.who}</th><th>{C.field}</th><th>{C.before}</th><th>{C.after}</th><th>{C.reason}</th></tr></thead>
        <tbody>
          {pageItems.map((h) => {
            const changes = h.changes?.length ? h.changes : [null]
            return (
              <Fragment key={h.id}>
                {changes.map((c, i) => (
                  <tr key={`${h.id}-${i}`} data-testid="history-row">
                    {i === 0 && (
                      <>
                        <td rowSpan={changes.length} className="st-num" style={{ whiteSpace: 'nowrap', verticalAlign: 'top' }}><HDate at={h.at} /></td>
                        <td rowSpan={changes.length} style={{ verticalAlign: 'top' }}><b>{h.action}</b></td>
                        <td rowSpan={changes.length} style={{ verticalAlign: 'top' }}>
                          {h.actor}
                          {h.typed_by && <div className="st-sub">{T.history.typedBy(h.typed_by)}</div>}
                          {h.approver && <div className="st-sub">{T.history.approver(h.approver)}</div>}
                        </td>
                      </>
                    )}
                    <td>{c?.label}</td>
                    <td style={{ color: 'var(--d-text-3)' }}>{c?.old ?? ''}</td>
                    <td>{c?.new ?? ''}</td>
                    {i === 0 && <td rowSpan={changes.length} style={{ verticalAlign: 'top' }}>{h.reason}</td>}
                  </tr>
                ))}
              </Fragment>
            )
          })}
        </tbody>
      </table>
      <StaffPager {...pager} />
    </div>
  )
}
