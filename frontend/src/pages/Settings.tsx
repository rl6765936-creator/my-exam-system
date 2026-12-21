import { useRef, useState } from 'react'
import { put } from '../api'
import { useAuth } from '../auth'
import { DateInput, HDate } from '../components/HDate'
import { StaffHead } from '../components/StaffUI'
import { useApi } from '../hooks'
import { Field, Seg, useAct } from '../ui'
import { T } from '../texts'
import { approvalEmailValue } from './Approvals'
import '../design-staff-admin.css'

const X = T.staffAdmin

export default function Settings() {
  const { me, has, refresh } = useAuth()
  const act = useAct()
  const base = useApi<any>(has('coordinator') ? '/basedata' : null)
  const initial = { landing: 'home', board_days: 10, sort: 'urgency', board_filter: 'all', board_view: 'week', approval_email: 'digest', collapsed: {}, ...(me?.settings || {}) } as Record<string, any>
  const [s, setS] = useState<Record<string, any>>(initial)
  // הערכים השמורים לאחרונה: לפיהם מחושב "יש שינויים שלא נשמרו" (שמירה לא משתנה, הכפתור פעיל תמיד)
  const saved = useRef<Record<string, any>>(initial)
  const dirty = JSON.stringify(s) !== JSON.stringify(saved.current)
  const [until, setUntil] = useState('')
  const [sub, setSub] = useState('')
  const save = async () => { if (await act(() => put('/me/settings', { settings: s }), T.settings.saved)) { saved.current = s; refresh() } }
  const Z = ({ k, l }: { k: string; l: string }) => (
    <label className="check"><input type="checkbox" checked={!!s.collapsed?.[k]} onChange={(e) => setS({ ...s, collapsed: { ...s.collapsed, [k]: e.target.checked } })} /> {l} {T.settings.collapsed}</label>
  )
  const coord = has('coordinator')
  return (
    <div className="sa-page sa-settings">
      <StaffHead title={T.settings.title} sub={T.settings.sub} />
      <section className="st-card sa-block" aria-labelledby="sa-set-view">
        <div className="sa-block-head">
          <h2 id="sa-set-view">{X.settingsViewTitle}</h2>
          <p>{X.settingsViewSub}</p>
        </div>
        {coord && (
          <>
            <div className="sa-row"><Field as="group" label={T.settings.landing}><Seg value={s.landing} onChange={(v) => setS({ ...s, landing: v })} options={[['home', T.settings.landingHome], ['board', T.settings.landingBoard]]} /></Field></div>
            <div className="sa-row"><Field as="group" label={T.settings.boardDays}><Seg value={Number(s.board_days)} onChange={(v) => setS({ ...s, board_days: v })} options={[[5, T.settings.days5], [10, T.settings.days10], [20, T.settings.days20]]} /></Field></div>
            <div className="sa-row"><Field as="group" label={T.settings.sort}><Seg value={s.sort} onChange={(v) => setS({ ...s, sort: v })} options={[['urgency', T.settings.sortUrgency], ['type', T.settings.sortType]]} /></Field></div>
            <div className="sa-row"><Field as="group" label={T.settings.boardFilter}><Seg value={s.board_filter} onChange={(v) => setS({ ...s, board_filter: v })} options={[['mine', T.settings.filterMine], ['my_students', T.settings.filterMyStudents], ['my_spec', T.settings.filterMySpec], ['all', T.settings.filterAll]]} /></Field></div>
          </>
        )}
        <div className="sa-row"><Field as="group" label={T.settings.boardView}><Seg value={s.board_view} onChange={(v) => setS({ ...s, board_view: v })} options={[['week', T.settings.viewWeek], ['month', T.settings.viewMonth]]} /></Field></div>
      </section>
      {coord && (
        <section className="st-card sa-block" aria-labelledby="sa-set-mail">
          <div className="sa-block-head">
            <h2 id="sa-set-mail">{X.settingsMailTitle}</h2>
            <p>{X.settingsMailSub}</p>
          </div>
          <div className="sa-row"><Field as="group" label={T.settings.zones}><div className="row wrap"><Z k="sent" l={T.settings.zoneSent} /><Z k="board" l={T.settings.zoneBoard} /><Z k="counters" l={T.settings.zoneCounters} /></div></Field></div>
          <div className="sa-row"><Field as="group" label={T.settings.approvalEmail} hint={T.approvals.emailHint}><Seg value={approvalEmailValue(s.approval_email)} onChange={(v) => setS({ ...s, approval_email: v })} options={[['immediate', T.settings.emailImmediate], ['digest', T.settings.emailDigest]]} /></Field></div>
        </section>
      )}
      {coord && (
        <section className="st-card sa-block" aria-labelledby="sa-set-absence">
          <div className="sa-block-head">
            <h2 id="sa-set-absence">{T.settings.absenceTitle}</h2>
          </div>
          {me?.unavailable ? (
            <div className="sa-row">
              <div className="st-notice st-notice-red">{T.settings.unavailableUntil} <HDate d={me.unavailable.until} long />. {T.settings.substitute} {me.unavailable.substitute}.</div>
              <button className="st-btn" onClick={async () => { if (await act(() => put('/me/availability', { until: null }), T.settings.welcomeBack)) refresh() }}>{T.settings.backEarly}</button>
            </div>
          ) : (
            <>
              <div className="sa-row"><p className="sa-add-hint" style={{ margin: 0 }}>{T.settings.absenceHint}</p></div>
              <div className="sa-row"><Field label={T.settings.until}><DateInput value={until} onChange={(e) => setUntil(e.target.value)} /></Field></div>
              <div className="sa-row">
                <Field label={T.settings.substituteRequired}>
                  <select value={sub} onChange={(e) => setSub(e.target.value)}>
                    <option value="">{T.settings.chooseCoordinator}</option>
                    {base.data?.coordinators.filter((c: any) => c.id !== me?.id).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </Field>
              </div>
              <div className="sa-row">
                <button className="st-btn st-btn-primary" disabled={!until || !sub} onClick={async () => { if (await act(() => put('/me/availability', { until, substitute_id: Number(sub) }), T.settings.savedShort)) refresh() }}>{T.settings.markAbsence}</button>
              </div>
            </>
          )}
        </section>
      )}
      <div className="sa-sticky-bottom">
        <button className="st-btn st-btn-primary" onClick={save}>{T.settings.save}</button>
        <span className={'sa-sticky-state' + (dirty ? ' is-dirty' : '')} role="status">{dirty ? X.unsaved : X.allSaved}</span>
      </div>
    </div>
  )
}
