// מסך בקשות השלמה למרכזת (M3, #148 חלק 031; STAFF-v6 מסך 03): פס שלבים ומלבן עם לשוניות, 8 בעמוד.
// פתיחה של שורה מציגה את הפעולות שלה (אישור, דחייה עם נימוק, "תגשי אליי"). "טיפול מרוכז" מחזיר את אישור המסומנות.
import { useState } from 'react'
import { Chip, STAFF_PAGE_SIZE, StaffEmpty, StaffHead, StaffPanel, StaffPipeline, StaffRow, usePaged } from '../components/StaffUI'
import { HDate } from '../components/HDate'
import '../design-staff-makeups.css'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Loading } from '../ui'
import { MakeupPaymentStatus } from '../components/MakeupPayments'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'

const X = T.staffMakeups

export default function Eligibility() {
  const { data, error, reload } = useApi<EligibilityRow[]>('/makeup-requests/eligibility')
  const [tab, setTab] = useState<'all' | 'overdue'>('all')
  const [openId, setOpenId] = useState<number | null>(null)
  const [bulk, setBulk] = useState(false)
  const rows = data ?? []
  const overdue = rows.filter((r) => r.overdue)
  const shown = tab === 'overdue' ? overdue : rows
  const paged = usePaged(shown, STAFF_PAGE_SIZE, tab)
  const open = rows.find((r) => r.id === openId) ?? null
  return (
    <div className="sx-page">
      <StaffHead title={T.makeups.eligTitle} sub={T.makeups.eligSub}>
        {rows.length > 1 && <button type="button" className="st-btn" aria-pressed={bulk} onClick={() => { setBulk(!bulk); setOpenId(null) }}>{bulk ? X.bulkOff : X.bulkOn}</button>}
      </StaffHead>
      {!data ? <Loading error={error} /> : !rows.length ? <StaffEmpty title={T.makeups.eligEmpty} /> : (
        <>
          <StaffPipeline label={X.eligPipeline} active={tab === 'overdue' ? 'overdue' : 'waiting'} steps={[
            { key: 'chose', label: X.eligStepChose, count: rows.filter((r) => r.slot).length, hint: T.pipeHints.elig.chose },
            { key: 'waiting', label: X.eligTiles.waiting, count: rows.length, hint: T.pipeHints.elig.waiting },
            { key: 'overdue', label: X.eligTiles.overdue, count: overdue.length, hint: T.pipeHints.elig.overdue },
          ]} onStep={(k) => { setTab(k === 'overdue' ? 'overdue' : 'all'); setOpenId(null) }} />
          <StaffPanel label={X.eligListLabel} activeTab={tab} onTab={(k) => { setTab(k as 'all' | 'overdue'); setOpenId(null) }} pager={paged.pager}
            tabs={[{ key: 'all', label: X.eligTiles.waiting, count: rows.length }, { key: 'overdue', label: X.eligTiles.overdue, count: overdue.length, hot: overdue.length > 0 }]}
            empty={<div className="st-panel-empty">{T.makeups.eligEmpty}</div>}>
            {paged.pageItems.length ? (bulk ? <div className="t-wrap"><EligibilityTable rows={paged.pageItems} onDone={reload} /></div> : paged.pageItems.map((r, i) => (
              <div key={r.id} data-testid={`elig-row-${r.id}`}>
                <StaffRow name={r.student} avatar={r.student.trim().charAt(0)} avatarIdx={i} hot={r.id === openId}
                  sub={<>{r.event} · <HDate d={r.event_date} />{r.home_class ? ` · ${r.home_class}` : ''}</>}
                  chips={<>{r.overdue && <Chip tone="red">{T.makeups.reminder}</Chip>}{(r.see_me) && <Chip tone="yellow">{T.makeups.seeMeTag}</Chip>}</>}
                  onOpen={() => setOpenId(r.id === openId ? null : r.id)} label={`${X.eligOpen}: ${r.student}`} />
              </div>
            ))) : null}
          </StaffPanel>
          {open && !bulk && (
            <section className="st-flush sx-detail-below" aria-label={`${X.eligOpen}: ${open.student}`}>
              <div className="t-wrap"><EligibilityTable key={open.id} rows={[open]} onDone={() => { setOpenId(null); reload() }} /></div>
            </section>
          )}
        </>
      )}
      <MakeupPaymentStatus />
    </div>
  )
}
