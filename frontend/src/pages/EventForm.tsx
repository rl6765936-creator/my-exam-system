import { useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, errorText, post, put } from '../api'
import { applyAssistantPrefill, type AssistantState } from '../assistant'
import { useAuth } from '../auth'
import { DateInput, HDate } from '../components/HDate'
import { Alternatives, CheckStatus, ClashPanel, type Analysis } from '../components/ClashPanel'
import { FindDayDialog } from '../components/FindDayDialog'
import LoadCalendar from '../components/LoadCalendar'
import ParticipantsPicker, { type Candidate } from '../components/ParticipantsPicker'
import { emptyEventForm, eventFieldsFor, formToRequest, hoursToMinutes, minutesToHours, validateEventForm, type EventFormValues } from '../eventForm'
import { savedEventMessage } from '../eventStatus'
import { askExceptionalDay, needsExceptionalConfirm } from '../exceptionalDay'
import { useApi } from '../hooks'
import { T } from '../texts'
import { EV_TYPES, EXAM_TYPES, Field, Loading, Seg, useAct, useToast } from '../ui'
import '../design-staff-events.css'
import { StaffHead } from '../components/StaffUI'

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
  const [fridayOk, setFridayOk] = useState('') // FIX36: התאריך שאושר כמקרה חריג (נשלח שוב עם כל המשך)
  const [live, setLive] = useState<Analysis | null>(null) // בדיקה בלי שמירה (POST /conflicts/check)
  const [checking, setChecking] = useState(false)
  const [urgent, setUrgent] = useState(false)
  const [busy, setBusy] = useState(false)
  // "שכפול אירוע": /events/new?copy=<id> – אירוע חדש עם פרטי האירוע הקיים, בלי תאריך
  const copyId = id ? null : sp.get('copy')
  const loadId = id || copyId
  const [loaded, setLoaded] = useState(!loadId)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [editOwner, setEditOwner] = useState<number | null>(null) // בעריכה: המרכזת האחראית על האירוע
  const [findOpen, setFindOpen] = useState(false) // "מצאי לי יום" (U4 #409)
  const set = (k: keyof EventFormValues, v: any) => { setF((x) => ({ ...x, [k]: v })); setAnalysis(null) }

  // עוזרת חכמה (החלטה 1740): ערכים ב-state של הניווט ממלאים טופס חדש. רק ממלאים – השמירה והבדיקות כרגיל
  const loc = useLocation()
  const fromAssistant = id || copyId ? undefined : (loc.state as AssistantState | null)?.assistantEvent
  const scrollToPublish = !!fromAssistant && !!(loc.state as AssistantState | null)?.assistantScroll
  useEffect(() => {
    if (!fromAssistant) return
    setF(applyAssistantPrefill({ ...emptyEventForm(), date: sp.get('date') || '' }, fromAssistant))
    if (fromAssistant.on_behalf_of && has('secretary')) setOnBehalf(fromAssistant.on_behalf_of)
    setAnalysis(null)
    setTried(false)
  }, [loc.key]) // eslint-disable-line react-hooks/exhaustive-deps
  // מהשיחה ("פתחי את הטופס"): גלילה לכפתור "בדיקה ופרסום" אחרי שהטופס נטען
  const formReady = !!base.data && loaded
  useEffect(() => {
    if (scrollToPublish && formReady) document.getElementById('ef-publish')?.scrollIntoView?.({ block: 'center' })
  }, [loc.key, formReady]) // eslint-disable-line react-hooks/exhaustive-deps

  const isCoord = has('coordinator')
  const secretaryMode = has('secretary') && (!isCoord || onBehalf !== '')
  // בעריכה הקבוצות והמקצועות הם של בעלת האירוע, גם כשמזכירה הקלידה אותו בשם מרכזת (FIX30)
  const ownerId = id ? editOwner : secretaryMode ? (onBehalf || null) : me?.id
  const otherOwner = id ? editOwner !== null && editOwner !== me?.id : secretaryMode

  // עריכה של אירוע קיים (לפני פרסום), או שכפול שלו לאירוע חדש (בלי תאריך ובלי שינויי משתתפות)
  useEffect(() => {
    if (!loadId) return
    api(`/events/${loadId}`).then((e) => {
      setF({
        type: e.type, title: e.title, subject_id: e.subject_id ?? '', group: `${e.group_type}:${e.group_id ?? ''}`, date: copyId ? '' : sp.get('date') || e.date,
        time: e.time, prep_start: copyId ? '' : e.prep_start || '', duration_hours: minutesToHours(e.duration_minutes), teacher_name: e.teacher_name || '',
        description: e.description || '', internal_notes: e.internal_notes || '', fixed: e.fixed, blocked_before: e.blocked_before,
        blocked_after: e.blocked_after, postponable: e.postponable, max_postpone_days: e.max_postpone_days ?? '', allow_advance: e.allow_advance,
        max_advance_days: e.max_advance_days ?? '', partial_class: !!e.partial_class,
      })
      if (copyId) {
        // מזכירה שמשכפלת אירוע של מרכזת: האירוע החדש נפתח בשם אותה מרכזת, כדי שהקבוצה והמקצוע יוצעו
        if (has('secretary') && e.owner?.id && e.owner.id !== me?.id) setOnBehalf(e.owner.id)
      } else {
        setExclude((e.participants || []).filter((p: any) => p.manually_excluded).map((p: any) => p.student_id))
        setAdd((e.participants || []).filter((p: any) => p.origin === 'manual' && !p.manually_excluded).map((p: any) => p.student_id))
        setEditOwner(e.owner?.id ?? null)
      }
      setLoaded(true)
    }).catch((x) => setLoadError(errorText(x)))
  }, [loadId]) // eslint-disable-line react-hooks/exhaustive-deps

  const groups = useMemo(() => {
    if (!base.data) return []
    // התמחות שהורדה מהבחירה לא מוצעת, חוץ מהקבוצה שכבר נבחרה באירוע הזה (FIX71, החלטה 1431)
    const selectableSpec = (sid: number | null | undefined) => {
      if (sid == null) return true
      const s = base.data.specializations.find((x: any) => x.id === sid)
      return !s || s.active !== false || f.group === `specialization:${sid}`
    }
    const out: { v: string; l: string }[] = []
    if (!otherOwner && me) {
      for (const g of me.groups) {
        if (g.group_type === 'institution' && EXAM_TYPES.includes(f.type)) continue
        if (!selectableSpec(g.group_type === 'specialization' ? g.group_id : null)) continue
        out.push({ v: `${g.group_type}:${g.group_id ?? ''}`, l: g.name })
      }
      return out
    }
    const c = base.data.coordinators.find((x: any) => x.id === ownerId)
    if (!c) return out
    for (const sid of c.specialization_ids) {
      const s = base.data.specializations.find((x: any) => x.id === sid)
      if (s && selectableSpec(s.id)) out.push({ v: `specialization:${s.id}`, l: s.name })
    }
    if (c.kodesh) {
      for (const h of base.data.home_classes) out.push({ v: `home_class:${h.id}`, l: h.name })
      if (!EXAM_TYPES.includes(f.type)) out.push({ v: 'institution:', l: T.eventForm.institution })
    }
    return out
  }, [base.data, me, otherOwner, ownerId, f.type, f.group])

  // מקצוע או התמחות שהורדו מהבחירה לא מוצעים, חוץ ממה שכבר נבחר באירוע הזה (FIX71, החלטה 1431)
  const subjects = (base.data?.subjects || []).filter((s: any) => s.coordinator_id === ownerId && (s.active !== false || s.id === f.subject_id))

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

  // בדיקה חוזרת בלי שמירה כשהטופס שלם (גם אחרי בחירת מועד חלופי): מה יקרה אם תשמרי עכשיו
  const checkKey = JSON.stringify(body())
  const formValid = Object.keys(validateEventForm(f)).length === 0 && (!secretaryMode || !!ownerId)
  useEffect(() => {
    setLive(null)
    if (!formValid) return
    let alive = true
    const t = setTimeout(() => {
      setChecking(true)
      post('/conflicts/check', { ...body(), event_id: id ? Number(id) : null })
        .then((r) => { if (alive) setLive(r) })
        .catch(() => { if (alive) setLive(null) })
        .finally(() => { if (alive) setChecking(false) })
    }, 400)
    return () => { alive = false; clearTimeout(t) }
  }, [checkKey, formValid, id]) // eslint-disable-line react-hooks/exhaustive-deps

  // "מצאי לי יום" (U4 #409): צריך קבוצה, ומזכירה – גם מרכזת. השדות נלקחים מהטופס
  const findBlocked = !f.group ? T.findDay.needGroup : secretaryMode && !ownerId ? T.findDay.needCoordinator : null
  const findForm = () => {
    const r = formToRequest(f)
    return {
      type: r.type, subject_id: r.subject_id, group_type: r.group_type, group_id: r.group_id, exclude_ids: exclude, add_ids: add,
      on_behalf_of: secretaryMode ? onBehalf || null : null, blocked_before: r.blocked_before, blocked_after: r.blocked_after,
      duration_minutes: r.duration_minutes, exclude_event_id: id ? Number(id) : null,
    }
  }
  const pickFound = (d: string, t: string | null) => {
    setF((x) => ({ ...x, date: d, time: t || x.time }))
    setAnalysis(null)
    setFindOpen(false)
    toast(T.findDay.picked)
  }

  const submit = async (extra: any = {}) => {
    setTried(true)
    if (Object.keys(validateEventForm(f)).length) { toast(T.eventForm.invalid, true); return }
    setBusy(true)
    const all = fridayOk && fridayOk === f.date ? { ...extra, confirm_friday: true } : extra
    const r = await act(() => (id ? put(`/events/${id}`, body(all)) : post('/events', body(all))))
    setBusy(false)
    if (!r) return
    if (needsExceptionalConfirm(r)) {
      // מבחן ביום שישי רק במקרה חריג (החלטה 1060): שואלות, ואם אישרה – שולחות שוב עם האישור
      if (askExceptionalDay(r.exceptional_day)) {
        setFridayOk(f.date)
        await submit({ ...extra, confirm_friday: true })
      }
      return
    }
    if (r.saved) {
      toast(savedEventMessage(r.status))
      // מועד לא סופי: מיד בשמירה ההודעה עם "לאשר ולפרסם" ו"לבטל" (עסקי §5.1.2 סעיף 2)
      nav(`/events/${r.event?.id ?? id}${r.status === 'draft' ? '?draft_saved=1' : ''}`)
    } else setAnalysis(r)
  }

  if (!base.data || !loaded) return <Loading error={loadError || base.error} />

  return (
    <div>
      <StaffHead title={id ? T.eventForm.editTitle : T.eventForm.newTitle} sub={f.date ? <HDate d={f.date} long /> : T.eventForm.sub} />
      <div className="se-form">
        <div className="se-form-main">
          <section className="st-card" aria-labelledby="ef-basics">
          <h2 className="st-section-h" id="ef-basics">{T.stEvents.formBasics}</h2>
          <p className="st-sub st-help">{T.stEvents.formBasicsHelp}</p>
          {has('secretary') && !id && (
            <Field label={T.eventForm.onBehalf} hint={isCoord ? T.eventForm.onBehalfHintCoord : T.eventForm.onBehalfHint}>
              <select value={onBehalf} onChange={(e) => { setOnBehalf(e.target.value ? Number(e.target.value) : ''); set('group', '') }}>
                <option value="">{isCoord ? T.eventForm.mine : T.eventForm.chooseCoordinator}</option>
                {base.data.coordinators.filter((c: any) => c.id !== me?.id).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </Field>
          )}
          <div>
            <div className="field"><span>{T.eventForm.type}</span></div>
            <div className="se-types">
              {Object.entries(EV_TYPES).map(([k, v]) => (
                <button key={k} type="button" className={'st-filter' + (f.type === k ? ' st-filter-on' : '')} aria-pressed={f.type === k} onClick={() => set('type', k)}>
                  <span className="se-type-dot" style={{ background: v.color }} aria-hidden="true" />{v.label}
                </button>
              ))}
            </div>
          </div>
          <div className="form-grid">
            {fl.subject ? (
              <Field label={T.eventForm.subject}>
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
            <Field label={T.eventForm.name} required error={errors.title}>
              <input type="text" value={f.title} onChange={(e) => set('title', e.target.value)} />
            </Field>
            <Field label={T.eventForm.teacher} hint={T.eventForm.shownIfFilled}><input type="text" value={f.teacher_name} onChange={(e) => set('teacher_name', e.target.value)} /></Field>
            <Field label={T.eventForm.description} hint={T.eventForm.shownIfFilled} className="full"><textarea value={f.description} onChange={(e) => set('description', e.target.value)} /></Field>
            <Field label={T.eventForm.internalNotes} hint={T.eventForm.internalNotesHint} className="full"><textarea value={f.internal_notes} onChange={(e) => set('internal_notes', e.target.value)} style={{ minHeight: 50 }} /></Field>
          </div>
          </section>
          <section className="st-card" aria-labelledby="ef-when">
            <h2 className="st-section-h" id="ef-when">{T.stEvents.formWhen}</h2>
            <p className="st-sub st-help">{T.stEvents.formWhenHelp}</p>
            <div className="form-grid">
            <Field label={T.eventForm.group} required error={errors.group}>
              <select value={f.group} onChange={(e) => { set('group', e.target.value); setExclude([]); setAdd([]) }}>
                <option value="">{T.eventForm.chooseGroup}</option>
                {groups.map((g) => <option key={g.v} value={g.v}>{g.l}</option>)}
              </select>
            </Field>
            <Field label={T.eventForm.time} required error={errors.time}><input type="time" value={f.time} onChange={(e) => set('time', e.target.value)} /></Field>
            <Field label={T.eventForm.date} required error={errors.date} hint={T.eventForm.dateHint}><DateInput value={f.date} onChange={(e) => set('date', e.target.value)} /></Field>
            <div className="full row wrap">
              <button type="button" className="st-btn st-btn-sm" disabled={!!findBlocked} aria-describedby="find-day-hint" onClick={() => setFindOpen(true)}>{T.findDay.open}</button>
              <small id="find-day-hint" className="faint">{findBlocked || T.findDay.openHint}</small>
            </div>
            {fl.prepStart && (
              <Field label={T.eventForm.prepStart} error={errors.prep_start}><DateInput value={f.prep_start} max={f.date || undefined} onChange={(e) => set('prep_start', e.target.value)} /></Field>
            )}
            <Field label={T.eventForm.duration} hint={fl.blockedDays ? T.eventForm.durationHintBlocked : T.eventForm.shownIfFilled} error={errors.duration_hours}><input type="number" min={0.25} step={0.25} value={f.duration_hours} aria-label={T.eventForm.durationAria} onChange={(e) => set('duration_hours', numIn(e.target.value))} /></Field>
            {fl.blockedDays && (
              <>
                <Field label={T.eventForm.blockedBefore} required error={errors.blocked_before} hint={T.eventForm.blockedBeforeHint}><input type="number" min={0} value={f.blocked_before} onChange={(e) => set('blocked_before', numIn(e.target.value))} /></Field>
                <Field label={T.eventForm.blockedAfter} error={errors.blocked_after} hint={T.eventForm.blockedAfterHint}><input type="number" min={0} value={f.blocked_after} onChange={(e) => set('blocked_after', numIn(e.target.value))} /></Field>
                <label className="check full"><input type="checkbox" checked={f.partial_class} onChange={(e) => set('partial_class', e.target.checked)} /> {T.eventForm.partialClass}</label>
              </>
            )}
            </div>
          </section>
          <section className="st-card" aria-labelledby="ef-rules">
            <h2 className="st-section-h" id="ef-rules">{T.stEvents.formRules}</h2>
            <p className="st-sub st-help">{T.stEvents.formRulesHelp}</p>
          <div className="stack-sm">
            <div className="field"><span>{T.eventForm.fixedOrFlexible}<b className="req" title={T.eventForm.required}> *</b></span></div>
            {fl.fixedLocked ? (
              <div className="faint" data-testid="fixed-locked">{T.eventForm.fixedLocked}</div>
            ) : (
              <Seg value={f.fixed ? 1 : 0} onChange={(v) => set('fixed', v === 1)}
                options={[[0, T.eventForm.flexibleOption], [1, T.eventForm.fixedOption]]} />
            )}
          </div>
          {fl.postpone !== 'hidden' && (
            <div className="row wrap" style={{ gap: 22 }}>
              <label className="check"><input type="checkbox" disabled={fl.postpone === 'locked'} checked={fl.postpone === 'editable' && f.postponable} onChange={(e) => set('postponable', e.target.checked)} /> {T.eventForm.postponable}</label>
              {fl.postpone === 'editable' && f.postponable && (
                <label className="check">{T.eventForm.upTo} <input type="number" min={1} style={{ width: 80 }} value={f.max_postpone_days} aria-label={T.eventForm.maxPostponeAria} onChange={(e) => set('max_postpone_days', numIn(e.target.value))} /> {T.eventForm.schoolDays}</label>
              )}
              <label className="check"><input type="checkbox" disabled={fl.postpone === 'locked'} checked={fl.postpone === 'editable' && f.allow_advance} onChange={(e) => set('allow_advance', e.target.checked)} /> {T.eventForm.allowAdvance}</label>
              {fl.postpone === 'editable' && f.allow_advance && (
                <label className="check">{T.eventForm.upTo} <input type="number" min={1} style={{ width: 80 }} value={f.max_advance_days} aria-label={T.eventForm.maxAdvanceAria} onChange={(e) => set('max_advance_days', numIn(e.target.value))} /> {T.eventForm.schoolDaysNoLimit}</label>
              )}
              {fl.postpone === 'locked' && <span className="faint">{T.eventForm.postponeLocked}</span>}
              {errors.max_postpone_days && <span className="err" role="alert">{errors.max_postpone_days}</span>}
              {errors.max_advance_days && <span className="err" role="alert">{errors.max_advance_days}</span>}
            </div>
          )}
          </section>
          {students && (
            <section className="st-card" aria-labelledby="ef-people">
              <h2 className="st-section-h" id="ef-people">{T.stEvents.formParticipants}</h2>
              <p className="st-sub st-help">{T.stEvents.formParticipantsHelp}</p>
              <ParticipantsPicker groupStudents={students} candidates={candidates} exclude={exclude} add={add}
                onExclude={setExclude} onAdd={setAdd} />
            </section>
          )}
          <section className="st-card" aria-labelledby="ef-check">
          <h2 className="st-section-h" id="ef-check">{T.stEvents.formCheck}</h2>
          <p className="st-sub st-help">{T.stEvents.formCheckHelp}</p>
          {!analysis && (
            <div className="se-submit">
              <CheckStatus a={live} checking={checking} />
              {live && <Alternatives a={live} onPick={(d) => set('date', d)} />}
              <div className="row">
                <button id="ef-publish" className="st-btn st-btn-primary big" disabled={busy} onClick={() => submit()}>{T.eventForm.checkAndPublish}</button>
                <button className="st-btn" disabled={busy} onClick={() => submit({ draft: true })}>{T.clash.saveDraft}</button>
              </div>
              <span className="faint">{T.draft.hint}</span>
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
          </section>
        </div>
        <div className="se-form-side">
          <LoadCalendar value={f.date} onPick={(d) => set('date', d)}
            query={{ group: f.group, exclude, add, eventId: undefined, excludeEventId: id ? Number(id) : undefined, type: f.type, blockedBefore: f.blocked_before, blockedAfter: f.blocked_after, time: f.time, durationMinutes: hoursToMinutes(f.duration_hours === '' ? null : Number(f.duration_hours)) }} />
        </div>
      </div>
      {findOpen && <FindDayDialog form={findForm()} onPick={pickFound} onClose={() => setFindOpen(false)} />}
    </div>
  )
}
