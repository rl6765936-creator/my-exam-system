// מסך אישור זכאות למרכזת (M3, #148 חלק 031): הבקשות שממתינות לזכאות במקצועות שלה.
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead } from '../ui'
import { MakeupPaymentStatus } from '../components/MakeupPayments'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'

export default function Eligibility() {
  const { data, error, reload } = useApi<EligibilityRow[]>('/makeup-requests/eligibility')
  return (
    <div>
      <PageHead title={T.makeups.eligTitle} sub={T.makeups.eligSub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{T.makeups.eligEmpty}</Empty> : (
        <div className="t-wrap"><EligibilityTable rows={data} onDone={reload} /></div>
      )}
      <MakeupPaymentStatus />
    </div>
  )
}
