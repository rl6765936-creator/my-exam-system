// מסך אישור זכאות למרכזת (M3, #148 חלק 031): הבקשות שממתינות לזכאות במקצועות שלה.
import { useAuth } from '../auth'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead } from '../ui'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'

export default function Eligibility() {
  const { has } = useAuth()
  const superMode = has('super_role') && !has('coordinator') // תפקיד-על (#201): כל המוסד, החלטה רק בדחוף או באיחור
  const { data, error, reload } = useApi<EligibilityRow[]>('/makeup-requests/eligibility')
  return (
    <div>
      <PageHead title={T.makeups.eligTitle} sub={superMode ? T.makeups.superSub : T.makeups.eligSub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{T.makeups.eligEmpty}</Empty> : (
        <div className="t-wrap"><EligibilityTable rows={data} onDone={reload} superMode={superMode} /></div>
      )}
    </div>
  )
}
