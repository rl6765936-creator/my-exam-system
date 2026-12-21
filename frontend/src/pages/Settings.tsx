import { useState } from 'react'
import { put } from '../api'
import { useAuth } from '../auth'
import { DateInput, HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Field, PageHead, Seg, useAct } from '../ui'
import { T } from '../texts'
import { approvalEmailValue } from './Approvals'

export default function Settings() {
  const { me, has, refresh } = useAuth()
  const act = useAct()
  const base = useApi<any>(has('coordinator') ? '/basedata' : null)
  const [s, setS] = useState<Record<string, any>>({ landing: 'home', board_days: 10, sort: 'urgency', board_filter: 'all', board_view: 'week', approval_email: 'digest', collapsed: {}, ...(me?.settings || {}) })
  const [until, setUntil] = useState('')
  const [sub, setSub] = useState('')
  const save = async () => { if (await act(() => put('/me/settings', { settings: s }), T.settings.saved)) refresh() }
  const Z = ({ k, l }: { k: string; l: string }) => (
    <label className="check"><input type="checkbox" checked={!!s.collapsed?.[k]} onChange={(e) => setS({ ...s, collapsed: { ...s.collapsed, [k]: e.target.checked } })} /> {l} {T.settings.collapsed}</label>
  )
  return (
    <div className="grid2" style={{ alignItems: 'start' }}>
      <div className="card stack">
        <PageHead title={T.settings.title} sub={T.settings.sub} />
        {has('coordinator') && (
          <>
            <Field as="group" label={T.settings.landing}><Seg value={s.landing} onChange={(v) => setS({ ...s, landing: v })} options={[['home', T.settings.landingHome], ['board', T.settings.landingBoard]]} /></Field>
            <Field as="group" label={T.settings.boardDays}><Seg value={Number(s.board_days)} onChange={(v) => setS({ ...s, board_days: v })} options={[[5, T.settings.days5], [10, T.settings.days10], [20, T.settings.days20]]} /></Field>
            <Field as="group" label={T.settings.sort}><Seg value={s.sort} onChange={(v) => setS({ ...s, sort: v })} options={[['urgency', T.settings.sortUrgency], ['type', T.settings.sortType]]} /></Field>
            <Field as="group" label={T.settings.zones}><div className="row wrap"><Z k="sent" l={T.settings.zoneSent} /><Z k="board" l={T.settings.zoneBoard} /><Z k="counters" l={T.settings.zoneCounters} /></div></Field>
            <Field as="group" label={T.settings.approvalEmail} hint={T.approvals.emailHint}><Seg value={approvalEmailValue(s.approval_email)} onChange={(v) => setS({ ...s, approval_email: v })} options={[['immediate', T.settings.emailImmediate], ['digest', T.settings.emailDigest]]} /></Field>
            <Field as="group" label={T.settings.boardFilter}><Seg value={s.board_filter} onChange={(v) => setS({ ...s, board_filter: v })} options={[['mine', T.settings.filterMine], ['my_students', T.settings.filterMyStudents], ['my_spec', T.settings.filterMySpec], ['all', T.settings.filterAll]]} /></Field>
          </>
        )}
        <Field as="group" label={T.settings.boardView}><Seg value={s.board_view} onChange={(v) => setS({ ...s, board_view: v })} options={[['week', T.settings.viewWeek], ['month', T.settings.viewMonth]]} /></Field>
        <button className="btn primary" onClick={save}>{T.settings.save}</button>
      </div>
      {has('coordinator') && (
        <div className="card stack">
          <h2>{T.settings.absenceTitle}</h2>
          {me?.unavailable ? (
            <div className="note">{T.settings.unavailableUntil} <HDate d={me.unavailable.until} long />. {T.settings.substitute} {me.unavailable.substitute}.
              <div style={{ marginTop: 8 }}><button className="btn" onClick={async () => { if (await act(() => put('/me/availability', { until: null }), T.settings.welcomeBack)) refresh() }}>{T.settings.backEarly}</button></div>
            </div>
          ) : (
            <>
              <div className="muted">{T.settings.absenceHint}</div>
              <Field label={T.settings.until}><DateInput value={until} onChange={(e) => setUntil(e.target.value)} /></Field>
              <Field label={T.settings.substituteRequired}>
                <select value={sub} onChange={(e) => setSub(e.target.value)}>
                  <option value="">{T.settings.chooseCoordinator}</option>
                  {base.data?.coordinators.filter((c: any) => c.id !== me?.id).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </Field>
              <button className="btn primary" disabled={!until || !sub} onClick={async () => { if (await act(() => put('/me/availability', { until, substitute_id: Number(sub) }), T.settings.savedShort)) refresh() }}>{T.settings.markAbsence}</button>
            </>
          )}
        </div>
      )}
    </div>
  )
}
