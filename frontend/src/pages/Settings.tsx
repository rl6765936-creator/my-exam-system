import { useState } from 'react'
import { put } from '../api'
import { useAuth } from '../auth'
import { long } from '../dates'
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
  const save = async () => { if (await act(() => put('/me/settings', { settings: s }), 'ההגדרות נשמרו')) refresh() }
  const Z = ({ k, l }: { k: string; l: string }) => (
    <label className="check"><input type="checkbox" checked={!!s.collapsed?.[k]} onChange={(e) => setS({ ...s, collapsed: { ...s.collapsed, [k]: e.target.checked } })} /> {l} מקופל</label>
  )
  return (
    <div className="grid2" style={{ alignItems: 'start' }}>
      <div className="card stack">
        <PageHead title="הגדרות" sub="נשמרות בשרת ועוברות איתך בין מחשבים" />
        {has('coordinator') && (
          <>
            <Field label="מסך פתיחה"><Seg value={s.landing} onChange={(v) => setS({ ...s, landing: v })} options={[['home', 'מסך הבית'], ['board', 'לוח מרכזי']]} /></Field>
            <Field label="טווח הלוח במסך הבית"><Seg value={Number(s.board_days)} onChange={(v) => setS({ ...s, board_days: v })} options={[[5, '5 ימים'], [10, '10 ימים'], [20, '20 ימים']]} /></Field>
            <Field label="מיון 'דורש טיפול'"><Seg value={s.sort} onChange={(v) => setS({ ...s, sort: v })} options={[['urgency', 'לפי דחיפות'], ['type', 'לפי סוג']]} /></Field>
            <Field label="אזורים במסך הבית"><div className="row wrap"><Z k="sent" l="בקשות ששלחתי" /><Z k="board" l="הלוח" /><Z k="counters" l="תמונת מצב" /></div></Field>
            <Field label="מייל על בקשת אישור רגילה" hint={T.approvals.emailHint}><Seg value={approvalEmailValue(s.approval_email)} onChange={(v) => setS({ ...s, approval_email: v })} options={[['immediate', 'מיד'], ['digest', 'רק בסיכום היומי']]} /></Field>
            <Field label="סינון ברירת מחדל בלוח"><Seg value={s.board_filter} onChange={(v) => setS({ ...s, board_filter: v })} options={[['mine', 'המבחנים שלי'], ['my_students', 'התלמידות שלי'], ['my_spec', 'ההתמחות שלי'], ['all', 'כל המוסד']]} /></Field>
          </>
        )}
        <Field label="תצוגת לוח"><Seg value={s.board_view} onChange={(v) => setS({ ...s, board_view: v })} options={[['week', 'שבועית'], ['month', 'חודשית']]} /></Field>
        <button className="btn primary" onClick={save}>שמירה</button>
      </div>
      {has('coordinator') && (
        <div className="card stack">
          <h2>היעדרות ומחליפה</h2>
          {me?.unavailable ? (
            <div className="note">את מסומנת כלא זמינה עד {long(me.unavailable.until)}. המחליפה: {me.unavailable.substitute}.
              <div style={{ marginTop: 8 }}><button className="btn" onClick={async () => { if (await act(() => put('/me/availability', { until: null }), 'ברוכה השבה')) refresh() }}>חזרתי מוקדם</button></div>
            </div>
          ) : (
            <>
              <div className="muted">המחליפה מקבלת את כל הבקשות שלך ופועלת בשמך עד התאריך. ההיסטוריה רושמת מי פעלה ובשם מי.</div>
              <Field label="לא זמינה עד"><input type="date" value={until} onChange={(e) => setUntil(e.target.value)} /></Field>
              <Field label="מחליפה (חובה)">
                <select value={sub} onChange={(e) => setSub(e.target.value)}>
                  <option value="">בחרי מרכזת</option>
                  {base.data?.coordinators.filter((c: any) => c.id !== me?.id).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </Field>
              <button className="btn primary" disabled={!until || !sub} onClick={async () => { if (await act(() => put('/me/availability', { until, substitute_id: Number(sub) }), 'נשמר')) refresh() }}>סימון היעדרות</button>
            </>
          )}
        </div>
      )}
    </div>
  )
}
