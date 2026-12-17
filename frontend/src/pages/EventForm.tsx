import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, post, put } from '../api'
import { useAuth } from '../auth'
import { addDays, dayName, iso, long, MONTHS, parse, short, todayIso, WD_SHORT } from '../dates'
import ParticipantsPicker, { type Candidate } from '../components/ParticipantsPicker'
import { emptyEventForm, eventFieldsFor, formToRequest, validateEventForm, type EventFormValues } from '../eventForm'
import { savedEventMessage } from '../eventStatus'
import { useApi } from '../hooks'
import { EV_TYPES, EXAM_TYPES, Field, Icon, Loading, PageHead, Seg, useAct, useToast } from '../ui'

export type Finding = {
  kind: string; subkind: string; subkind_label: string; title: string; date: string; group: string; owner_name: string
  approver_name: string; count: number; my_student_names: string[]; needs_approval_from_me: boolean; type?: string
}
export type Analysis = { findings: Finding[]; has_clash: boolean; needs_approval_from: string[]; alternatives: { date: string; level: number; load: number }[]; load_only?: boolean }

export default function EventForm() {
  const { id } = useParams()
  const [sp] = useSearchParams()
  const { me, has } = useAuth()
  const nav = useNavigate()
  const toast = useToast()
  const act = useAct()
  const base = useApi<any>('/basedata')
  const [f, setF] = useState<EventFormValues>({ ...emptyEventForm(), date: sp.get('date') || '' })
  const [tried, setTried] = useState(false) // השגיאות מוצגות אחרי ניסיון שמירה ראשון
  const [onBehalf, setOnBehalf] = useState<number | ''>('')
  const [exclude, setExclude] = useState<number[]>([])
  const [add, setAdd] = useState<number[]>([])
  const [students, setStudents] = useState<any[] | null>(null)
  const [candidates, setCandidates] = useState<Candidate[] | null>(null)
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const [urgent, setUrgent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(!id)
  const set = (k: keyof EventFormValues, v: any) => { setF((x) => ({ ...x, [k]: v })); setAnalysis(null) }

  const isCoord = has('coordinator')
  const secretaryMode = has('secretary') && (!isCoord || onBehalf !== '')
  const ownerId = secretaryMode ? (onBehalf || null) : me?.id

  // עריכה של אירוע קיים (לפני פרסום)
  useEffect(() => {
    if (!id) return
    api(`/events/${id}`).then((e) => {
      setF({
        type: e.type, title: e.title, subject_id: e.subject_id ?? '', group: `${e.group_type}:${e.group_id ?? ''}`, date: e.date,
        time: e.time, prep_start: e.prep_start || '', duration_minutes: e.duration_minutes ?? '', teacher_name: e.teacher_name || '',
        description: e.description || '', internal_notes: e.internal_notes || '', fixed: e.fixed, blocked_before: e.blocked_before,
        blocked_after: e.blocked_after, postponable: e.postponable, max_postpone_days: e.max_postpone_days ?? '', allow_advance: e.allow_advance,
      })
      setExclude((e.participants || []).filter((p: any) => p.manually_excluded).map((p: any) => p.student_id))
      setAdd((e.participants || []).filter((p: any) => p.origin === 'manual' && !p.manually_excluded).map((p: any) => p.student_id))
      setLoaded(true)
    })
  }, [id])

  const groups = useMemo(() => {
    if (!base.data) return []
    const out: { v: string; l: string }[] = []
    if (!secretaryMode && me) {
      for (const g of me.groups) {
        if (g.group_type === 'institution' && EXAM_TYPES.includes(f.type)) continue
        out.push({ v: `${g.group_type}:${g.group_id ?? ''}`, l: g.name })
      }
      return out
    }
    const c = base.data.coordinators.find((x: any) => x.id === ownerId)
    if (!c) return out
    for (const sid of c.specialization_ids) {
      const s = base.data.specializations.find((x: any) => x.id === sid)
      if (s) out.push({ v: `specialization:${s.id}`, l: s.name })
    }
    if (c.kodesh) {
      for (const h of base.data.home_classes) out.push({ v: `home_class:${h.id}`, l: h.name })
      if (!EXAM_TYPES.includes(f.type)) out.push({ v: 'institution:', l: 'כל המוסד' })
    }
    return out
  }, [base.data, me, secretaryMode, ownerId, f.type])

  const subjects = (base.data?.subjects || []).filter((s: any) => s.coordinator_id === ownerId)

  // תלמידות הקבוצה (להחרגה)
  useEffect(() => {
    setStudents(null)
    if (!f.group) return
    const [gt, gid] = f.group.split(':')
    api(`/groups/${gt}/${gid || 0}/students`).then(setStudents).catch(() => setStudents([]))
  }, [f.group])

  // מועמדות להוספה: תלמידות הקבוצות שבאחריות המרכזת (018)
  useEffect(() => {
    setCandidates(null)
    if (!id && !ownerId) return
    const url = id ? `/events/${id}/candidates`
      : `/participant-candidates?event_type=${f.type}${secretaryMode ? `&on_behalf_of=${ownerId}` : ''}`
    api(url).then(setCandidates).catch(() => setCandidates([]))
  }, [id, f.type, ownerId, secretaryMode])

  // השדות של הסוג שנבחר (עסקי §9.1). אותם כללים נבדקים גם בשרת
  const fl = eventFieldsFor(f.type)
  const errors = tried ? validateEventForm(f) : {}
  const numIn = (v: string) => (v === '' ? '' : Number(v))

  const body = (extra: any = {}) => ({
    ...formToRequest(f), exclude_ids: exclude, add_ids: add, on_behalf_of: secretaryMode ? onBehalf || null : null, ...extra,
  })

  const submit = async (extra: any = {}) => {
    setTried(true)
    if (Object.keys(validateEventForm(f)).length) { toast('יש שדות חובה שלא מולאו או שלא מולאו כמו שצריך', true); return }
    setBusy(true)
    const r = await act(() => (id ? put(`/events/${id}`, body(extra)) : post('/events', body(extra))))
    setBusy(false)
    if (!r) return
    if (r.saved) {
      toast(savedEventMessage(r.status))
      nav(`/events/${r.event?.id ?? id}`)
    } else setAnalysis(r)
  }

  if (!base.data || !loaded) return <Loading error={base.error} />

  return (
    <div>
      <PageHead title={id ? 'עריכת אירוע' : 'אירוע חדש'} sub={f.date ? long(f.date) : 'בחרי סוג, קבוצה ותאריך. הבדיקה מול הלוח נעשית לפני השמירה'} />
      <div style={{ display: 'grid', gridTemplateColumns: '1.25fr 1fr', gap: 24, alignItems: 'start' }}>
        <div className="card stack">
          {has('secretary') && !id && (
            <Field label="בשם מרכזת" hint={isCoord ? 'השאירי ריק כדי ליצור בשמך' : 'אירוע שמזכירה יוצרת נרשם בשם המרכזת, והמרכזת מקבלת עדכון'}>
              <select value={onBehalf} onChange={(e) => { setOnBehalf(e.target.value ? Number(e.target.value) : ''); set('group', '') }}>
                <option value="">{isCoord ? 'בשמי' : 'בחרי מרכזת'}</option>
                {base.data.coordinators.filter((c: any) => c.id !== me?.id).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </Field>
          )}
          <div>
            <div className="field"><span>סוג</span></div>
            <div className="row wrap" style={{ marginTop: 4 }}>
              {Object.entries(EV_TYPES).map(([k, v]) => (
                <button key={k} type="button" className={'btn sm' + (f.type === k ? ' mark' : '')} onClick={() => set('type', k)}
                  style={{ borderRightWidth: 6, borderRightColor: v.color }}>{v.label}</button>
              ))}
            </div>
          </div>
          <div className="form-grid">
            {fl.subject ? (
              <Field label="מקצוע">
                <select value={f.subject_id} onChange={(e) => {
                  const sid = e.target.value ? Number(e.target.value) : ''
                  const s = subjects.find((x: any) => x.id === sid)
                  setF((x) => ({ ...x, subject_id: sid, title: x.title || s?.name || '' }))
                  setAnalysis(null)
                }}>
                  <option value="">—</option>
                  {subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
            ) : <div />}
            <Field label="שם" required error={errors.title}>
              <input type="text" value={f.title} onChange={(e) => set('title', e.target.value)} />
            </Field>
            <Field label="קבוצה" required error={errors.group}>
              <select value={f.group} onChange={(e) => { set('group', e.target.value); setExclude([]); setAdd([]) }}>
                <option value="">בחרי קבוצה</option>
                {groups.map((g) => <option key={g.v} value={g.v}>{g.l}</option>)}
              </select>
            </Field>
            <Field label="שעה" required error={errors.time}><input type="time" value={f.time} onChange={(e) => set('time', e.target.value)} /></Field>
            <Field label="תאריך" required error={errors.date} hint="רק ביום לימודים"><input type="date" value={f.date} onChange={(e) => set('date', e.target.value)} /></Field>
            {fl.prepStart && (
              <Field label="תחילת תקופת הכנה" error={errors.prep_start}><input type="date" value={f.prep_start} max={f.date || undefined} onChange={(e) => set('prep_start', e.target.value)} /></Field>
            )}
            <Field label="משך (דקות)" hint="מוצג לתלמידות רק אם מולא" error={errors.duration_minutes}><input type="number" min={1} value={f.duration_minutes} onChange={(e) => set('duration_minutes', numIn(e.target.value))} /></Field>
            <Field label="שם המורה" hint="מוצג לתלמידות רק אם מולא"><input type="text" value={f.teacher_name} onChange={(e) => set('teacher_name', e.target.value)} /></Field>
            {fl.blockedDays && (
              <>
                <Field label="ימים חסומים לפני" required error={errors.blocked_before} hint="ימי לימודים שבהם אין מבחן אחר לאותן תלמידות"><input type="number" min={0} value={f.blocked_before} onChange={(e) => set('blocked_before', numIn(e.target.value))} /></Field>
                <Field label="ימים חסומים אחרי" error={errors.blocked_after} hint="בימי לימודים. ברירת מחדל 0"><input type="number" min={0} value={f.blocked_after} onChange={(e) => set('blocked_after', numIn(e.target.value))} /></Field>
              </>
            )}
            <Field label="תיאור לתלמידות" hint="מוצג לתלמידות רק אם מולא" className="full"><textarea value={f.description} onChange={(e) => set('description', e.target.value)} /></Field>
            <Field label="הערות פנימיות" hint="לא מוצגות לתלמידות. קבצים מצרפים אחרי השמירה, בלשונית הקבצים של האירוע (גם הם לא מוצגים לתלמידות)" className="full"><textarea value={f.internal_notes} onChange={(e) => set('internal_notes', e.target.value)} style={{ minHeight: 50 }} /></Field>
          </div>
          <div className="stack-sm">
            <div className="field"><span>קבוע או גמיש<b className="req" title="שדה חובה"> *</b></span></div>
            {fl.fixedLocked ? (
              <div className="faint" data-testid="fixed-locked">קבוע – מבחן חיצוני תמיד קבוע, ולא מוצע להזזה</div>
            ) : (
              <Seg value={f.fixed ? 1 : 0} onChange={(v) => set('fixed', v === 1)}
                options={[[0, 'גמיש – אפשר להציע להזיז'], [1, 'קבוע – לא מוצע להזזה']]} />
            )}
          </div>
          {fl.postpone !== 'hidden' && (
            <div className="row wrap" style={{ gap: 22 }}>
              <label className="check"><input type="checkbox" disabled={fl.postpone === 'locked'} checked={fl.postpone === 'editable' && f.postponable} onChange={(e) => set('postponable', e.target.checked)} /> ניתן לבקש דחייה</label>
              {fl.postpone === 'editable' && f.postponable && (
                <label className="check">עד <input type="number" min={1} style={{ width: 80 }} value={f.max_postpone_days} aria-label="מקסימום ימי דחייה" onChange={(e) => set('max_postpone_days', numIn(e.target.value))} /> ימי לימודים</label>
              )}
              <label className="check"><input type="checkbox" disabled={fl.postpone === 'locked'} checked={fl.postpone === 'editable' && f.allow_advance} onChange={(e) => set('allow_advance', e.target.checked)} /> מותר להקדים</label>
              {fl.postpone === 'locked' && <span className="faint">שדות הדחייה נעולים במבחן חיצוני</span>}
              {errors.max_postpone_days && <span className="err" role="alert">{errors.max_postpone_days}</span>}
            </div>
          )}
          {students && (
            <ParticipantsPicker groupStudents={students} candidates={candidates} exclude={exclude} add={add}
              onExclude={setExclude} onAdd={setAdd} />
          )}
          {!analysis && (
            <div className="row" style={{ borderTop: '2px solid var(--ink)', paddingTop: 14 }}>
              <button className="btn primary big" disabled={busy} onClick={() => submit()}>בדיקה ופרסום</button>
              <button className="btn" disabled={busy} onClick={() => submit({ draft: true })}>שמירה כמועד לא סופי</button>
              <span className="faint">מועד לא סופי לא נבדק ולא מוצג לתלמידות</span>
            </div>
          )}
          {analysis && (
            <ClashPanel a={analysis} urgent={urgent} setUrgent={setUrgent} busy={busy}
              onPick={(d) => set('date', d)}
              onSend={() => submit({ send_request: true, urgent })}
              onConfirmLoad={() => submit({ confirm_load: true })}
              onDraft={() => submit({ draft: true })}
              onBack={() => setAnalysis(null)} />
          )}
        </div>
        <div className="stack">
          <HeatPicker group={f.group} value={f.date} onPick={(d) => set('date', d)} />
        </div>
      </div>
    </div>
  )
}

/** לוח עומסים חודשי לבחירת תאריך. */
export function HeatPicker({ group, value, onPick, eventId }: { group: string; value: string; onPick: (d: string) => void; eventId?: number }) {
  const [month, setMonth] = useState((value || todayIso()).slice(0, 8) + '01')
  const [days, setDays] = useState<any[] | null>(null)
  useEffect(() => {
    if (!group && !eventId) { setDays(null); return }
    const [gt, gid] = group ? group.split(':') : ['', '']
    const start = month
    const d = parse(month); d.setMonth(d.getMonth() + 1, 0)
    post('/load', { start, end: iso(d), group_type: gt || null, group_id: gid ? Number(gid) : null, event_id: eventId ?? null, exclude_event_id: eventId ?? null })
      .then((r) => setDays(r.days)).catch(() => setDays([]))
  }, [group, month, eventId])
  const first = parse(month).getDay()
  const shift = (n: number) => { const d = parse(month); d.setMonth(d.getMonth() + n, 1); setMonth(iso(d)) }
  return (
    <div className="card">
      <div className="row spread" style={{ marginBottom: 10 }}>
        <h3>עומס לפי יום</h3>
        <div className="row">
          <button className="btn sm" onClick={() => shift(-1)}>‹</button>
          <b style={{ minWidth: 110, textAlign: 'center' }}>{MONTHS[parse(month).getMonth()]} {parse(month).getFullYear()}</b>
          <button className="btn sm" onClick={() => shift(1)}>›</button>
        </div>
      </div>
      {!group && !eventId ? <div className="empty">בחרי קבוצה כדי לראות את העומס של התלמידות שלה</div> : !days ? <div className="empty">טוען…</div> : (
        <>
          <div className="heat">
            {WD_SHORT.map((w) => <div key={w} className="hd">{w}</div>)}
            {Array.from({ length: first }).map((_, i) => <div key={'e' + i} />)}
            {days.map((d) => (
              <button key={d.date} disabled={!d.school_day} title={d.holiday || `ניקוד עומס ${d.score}`}
                className={(d.school_day ? `l${d.level}` : 'off') + (d.date === value ? ' sel' : '')}
                onClick={() => onPick(d.date)}>{parse(d.date).getDate()}</button>
            ))}
          </div>
          <div className="legend" style={{ marginTop: 10, fontSize: 14 }}>
            <span><i />פנוי</span><span><i style={{ background: 'var(--olive-soft)' }} />קל</span>
            <span><i style={{ background: 'var(--marker)' }} />בינוני</span><span><i style={{ background: 'var(--brick)' }} />כבד</span>
          </div>
        </>
      )}
    </div>
  )
}

export function FindingList({ findings }: { findings: Finding[] }) {
  return (
    <div className="stack-sm">
      {findings.map((x, i) => (
        <div key={i} className={'note ' + (x.kind === 'clash' ? 'bad' : '')} style={{ padding: '8px 12px' }}>
          <div className="row spread top">
            <b>{x.kind === 'clash' ? x.subkind_label : 'עומס ביום'}{x.title ? `: ${x.title}` : ''}</b>
            {x.date && <span className="num">{dayName(x.date)} {short(x.date)}</span>}
          </div>
          <div className="faint" style={{ color: 'var(--ink-2)' }}>
            {x.group && <>{x.group} · </>}<span className="num">{x.count}</span> תלמידות משותפות
            {x.approver_name && x.kind === 'clash' && <> · מאשרת: {x.approver_name}</>}
          </div>
          {x.my_student_names?.length > 0 && <div style={{ fontSize: 15 }}>מהתלמידות שלך: {x.my_student_names.join(', ')}</div>}
        </div>
      ))}
    </div>
  )
}

export function ClashPanel({ a, urgent, setUrgent, busy, onPick, onSend, onConfirmLoad, onDraft, onBack }: {
  a: Analysis; urgent: boolean; setUrgent: (v: boolean) => void; busy: boolean; onPick: (d: string) => void
  onSend: () => void; onConfirmLoad: () => void; onDraft?: () => void; onBack: () => void
}) {
  return (
    <div className="stack" style={{ borderTop: '3px solid var(--ink)', paddingTop: 14 }}>
      <h2><Icon name="exception" /> {a.load_only ? 'היום הזה עמוס' : 'נמצאו התנגשויות'}</h2>
      <FindingList findings={a.findings} />
      {a.alternatives?.length > 0 && (
        <div>
          <b>תאריכים פנויים קרובים:</b>
          <div className="row wrap" style={{ marginTop: 6 }}>
            {a.alternatives.map((x) => (
              <button key={x.date} className="btn sm" onClick={() => onPick(x.date)}>{dayName(x.date)} {short(x.date)} <span className={`tag ${x.level ? 'mark' : 'ok'}`}>{['פנוי', 'קל', 'בינוני', 'כבד'][x.level]}</span></button>
            ))}
          </div>
        </div>
      )}
      <div className="row wrap">
        {a.load_only ? (
          <button className="btn primary" disabled={busy} onClick={onConfirmLoad}>לפרסם בכל זאת</button>
        ) : (
          <>
            <button className="btn primary" disabled={busy} onClick={onSend}>שליחת בקשת אישור ל{a.needs_approval_from.join(' ול')}</button>
            <label className="check"><input type="checkbox" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} /> דחוף</label>
          </>
        )}
        {onDraft && <button className="btn" disabled={busy} onClick={onDraft}>שמירה כמועד לא סופי</button>}
        <button className="btn ghost" onClick={onBack}>חזרה לעריכה</button>
      </div>
    </div>
  )
}

export { addDays }
