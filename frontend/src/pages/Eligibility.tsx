// מסך אישור זכאות למרכזת (M3, #148 חלק 031): הבקשות שממתינות לזכאות במקצועות שלה.
import { StaffEmpty, StaffHead, StatTiles } from '../components/StaffUI'
import '../design-staff-makeups.css'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Loading } from '../ui'
import { MakeupPaymentStatus } from '../components/MakeupPayments'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'

const X = T.staffMakeups

export default function Eligibility() {
  const { data, error, reload } = useApi<EligibilityRow[]>('/makeup-requests/eligibility')
  const overdue = data?.filter((r) => r.overdue).length ?? 0
  return (
    <div>
      <StaffHead title={T.makeups.eligTitle} sub={T.makeups.eligSub} />
      {!data ? <Loading error={error} /> : !data.length ? <StaffEmpty title={T.makeups.eligEmpty} /> : (
        <>
          <StatTiles tiles={[
            { key: 'waiting', value: data.length, label: X.eligTiles.waiting, pct: 100, color: 'var(--d-blue)' },
            { key: 'overdue', value: overdue, label: X.eligTiles.overdue, pct: overdue ? 100 : 0, color: 'var(--d-red)' },
          ]} />
          <section className="st-flush" aria-label={X.eligListLabel}>
            <div className="t-wrap"><EligibilityTable rows={data} onDone={reload} /></div>
          </section>
        </>
      )}
      <MakeupPaymentStatus />
    </div>
  )
}
