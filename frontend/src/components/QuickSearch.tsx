// חיפוש מהיר בכל המערכת (U6, #445): Ctrl+K (או ⌘K) או לחיצה על "חיפוש" בסרגל העליון.
// השרת (GET /api/search) מחזיר עד 8 תוצאות לכל סוג, רק מה שמותר למשתמשת לראות, ואת הקישור לפי התפקיד שלה.
// נגישות: חלונית (role="dialog" דרך Modal), שדה combobox עם aria-activedescendant ורשימה role="listbox".
import { useEffect, useId, useMemo, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { hebDate } from '../dates'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { Modal } from '../ui'
import '../quickSearch.css'

type Item = components['schemas']['SearchItemOut']
type Result = components['schemas']['SearchOut']
const Q = T.quickSearch
const KINDS = ['students', 'events', 'groups', 'users'] as const
const MIN = 2
const DEBOUNCE_MS = 200

/** האם זה קיצור הפתיחה: Ctrl+K או ⌘K, גם כשהמקלדת בעברית (המקש K הוא "ל"). */
export const isOpenShortcut = (e: KeyboardEvent) =>
  (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key.toLowerCase() === 'k' || e.code === 'KeyK')

/** שורת המשנה של תוצאה, לפי הסוג. ת"ז רק מוסתרת (maskNationalId). */
function subLine(it: Item): string {
  if (it.kind === 'student') return [it.sub, it.national_id && maskNationalId(it.national_id)].filter(Boolean).join(' · ')
  if (it.kind === 'event') return [it.date && hebDate(it.date, true), it.sub].filter(Boolean).join(' · ')
  if (it.kind === 'group') return (it.sub && Q.groupKinds[it.sub]) || ''
  if (it.kind === 'user') return (it.sub && Q.userKinds[it.sub]) || ''
  return it.sub || ''
}

function SearchIcon() {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="square" aria-hidden>
      <circle cx="10.5" cy="10.5" r="6.5" /><path d="M15.5 15.5L21 21" />
    </svg>
  )
}

/** הכפתור בסרגל העליון, והחלונית עצמה. קיצור המקלדת פעיל בכל מסך של הצוות כל עוד הרכיב מוצג. */
export default function QuickSearch() {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!isOpenShortcut(e)) return
      e.preventDefault()
      setOpen(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <>
      <button type="button" className="qs-trigger" onClick={() => setOpen(true)} aria-haspopup="dialog"
        aria-keyshortcuts="Control+K Meta+K" title={Q.openHint}>
        <SearchIcon />
        <span className="qs-trigger-text">{Q.open}</span>
        <kbd aria-hidden>{Q.shortcut}</kbd>
      </button>
      {open && <SearchDialog onClose={() => setOpen(false)} />}
    </>
  )
}

export function SearchDialog({ onClose }: { onClose: () => void }) {
  const nav = useNavigate()
  const uid = useId()
  const [text, setText] = useState('')
  const [debounced, setDebounced] = useState('')
  const [active, setActive] = useState(0)
  useEffect(() => {
    const t = setTimeout(() => setDebounced(text.trim()), DEBOUNCE_MS)
    return () => clearTimeout(t)
  }, [text])
  const ready = debounced.length >= MIN
  const { data, error, loading } = useApi<Result>(ready ? `/search?q=${encodeURIComponent(debounced)}` : null)
  const shown = ready ? data : null

  // רשימה שטוחה לפי סדר התצוגה, בשביל החצים
  const items = useMemo(() => (shown ? KINDS.flatMap((k) => shown[k]) : []), [shown])
  useEffect(() => setActive(0), [items])
  const optId = (i: number) => `${uid}-opt-${i}`
  const listId = `${uid}-list`

  const go = (it: Item) => {
    onClose()
    nav(it.link, it.prefill ? { state: { prefill: it.prefill } } : undefined)
  }
  const onKey = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    if (!items.length) return
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => (a + 1) % items.length) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => (a - 1 + items.length) % items.length) }
    else if (e.key === 'Home') { e.preventDefault(); setActive(0) }
    else if (e.key === 'End') { e.preventDefault(); setActive(items.length - 1) }
    else if (e.key === 'Enter') { e.preventDefault(); go(items[active]) }
  }
  useEffect(() => {
    document.getElementById(optId(active))?.scrollIntoView?.({ block: 'nearest' })
  }, [active]) // eslint-disable-line

  let status = ''
  if (!ready) status = Q.minChars
  else if (error) status = Q.error
  else if (!shown) status = loading ? Q.searching : ''
  else status = items.length ? Q.results(items.length) : Q.nothing(debounced)

  let idx = 0
  return (
    <Modal title={Q.title} onClose={onClose} className="qs-modal">
      <input
        className="qs-input" type="search" autoFocus value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey}
        aria-label={Q.label} placeholder={Q.placeholder} autoComplete="off" spellCheck={false}
        role="combobox" aria-autocomplete="list" aria-expanded={items.length > 0} aria-controls={listId}
        aria-activedescendant={items.length ? optId(active) : undefined}
      />
      <p className="qs-status faint" role="status" aria-live="polite">{status}</p>
      <div id={listId} role="listbox" aria-label={Q.title} className="qs-list">
        {shown && KINDS.map((k) => {
          const group = shown[k]
          if (!group.length) return null
          const head = `${uid}-${k}`
          return (
            <div key={k} role="group" aria-labelledby={head} className="qs-group">
              <div id={head} className="qs-group-head" role="presentation">{Q.kinds[k]}</div>
              {group.map((it) => {
                const i = idx++
                const sub = subLine(it)
                return (
                  <div key={`${it.kind}-${it.id}`} id={optId(i)} role="option" aria-selected={i === active}
                    className={'qs-opt' + (i === active ? ' on' : '')}
                    onMouseMove={() => i !== active && setActive(i)} onMouseDown={(e) => e.preventDefault()} onClick={() => go(it)}>
                    <b>{it.title}</b>
                    {sub && <span className="faint">{sub}</span>}
                  </div>
                )
              })}
            </div>
          )
        })}
      </div>
      <p className="qs-keys faint" aria-hidden>{Q.keysHint}</p>
    </Modal>
  )
}
