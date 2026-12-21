import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorText, post } from '../../api'
import { apiKey } from '../../hooks'
import { T } from '../../texts'
import '../../design-updates.css'
import { kindLabel, shouldShowUpdates, UPDATES_SEEN_KEY, unreadUpdates, type UpdateNotice } from './updates'

const U = T.student.updates

/** חלונית עדכונים בכניסה: כל מה שלא נקרא ברשימה אחת. "קיבלתי" קורא את כולם; X רק סוגרת והעדכונים נשארים במונה. */
export default function UpdatesPopup() {
  const [items, setItems] = useState<UpdateNotice[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const nav = useNavigate()
  const qc = useQueryClient()
  useEffect(() => {
    if (sessionStorage.getItem(UPDATES_SEEN_KEY)) return
    let alive = true
    api<{ items: UpdateNotice[] }>('/me/notifications?unread=true')
      .then((r) => { if (alive && shouldShowUpdates(r.items, false)) setItems(unreadUpdates(r.items)) })
      .catch(() => {})
    return () => { alive = false }
  }, [])
  if (!items) return null
  const close = () => { sessionStorage.setItem(UPDATES_SEEN_KEY, '1'); setItems(null) }
  const refreshBell = () => qc.invalidateQueries({ queryKey: apiKey('/notifications') })
  const accept = async () => {
    try {
      await post('/me/notifications/read-all')
      refreshBell()
      close()
    } catch (e) {
      setErr(errorText(e))
    }
  }
  const open = (n: UpdateNotice) => { close(); if (n.link) nav(n.link) }
  return (
    <Overlay title={U.title(items.length)} onClose={close}>
      <ul className="dupd-list" aria-label={U.listLabel}>
        {items.map((n) => (
          <li key={n.id} className="dupd-item" data-kind={n.kind}>
            <div className="dupd-row">
              <span className="d-tag">{kindLabel(n.kind)}</span> <b>{n.title}</b>
              {n.link && n.link !== '/me' && <button className="d-link dupd-open" onClick={() => open(n)}>{U.open}</button>}
            </div>
            {n.body && <div className="dupd-body">{n.body}</div>}
          </li>
        ))}
      </ul>
      {err && <div className="dupd-err" role="alert">{err}</div>}
      <div className="dupd-foot">
        <button className="d-btn" onClick={accept}>{U.accept}</button>
        <span className="dupd-hint">{U.closeHint}</span>
      </div>
    </Overlay>
  )
}

/** חלון קופץ בסגנון העיצוב החדש: אותה התנהגות כמו Modal (פוקוס, Tab לולאה, Escape, לחיצה על הרקע). */
function Overlay({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const titleId = useId()
  const box = useRef<HTMLDivElement>(null)
  const [opener] = useState(() => document.activeElement as HTMLElement | null)
  useEffect(() => {
    if (box.current && !box.current.contains(document.activeElement)) box.current.focus()
    return () => { if (opener && opener.isConnected) opener.focus() }
  }, [opener])
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { e.stopPropagation(); onClose(); return }
    if (e.key !== 'Tab' || !box.current) return
    const els = [...box.current.querySelectorAll<HTMLElement>('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])')]
    if (!els.length) return
    const [a, z] = [els[0], els[els.length - 1]]
    if (e.shiftKey && (document.activeElement === a || document.activeElement === box.current)) { e.preventDefault(); z.focus() }
    else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus() }
  }
  return (
    <div className="dupd-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dupd" role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} ref={box} onKeyDown={onKey}>
        <div className="dupd-head">
          <h2 id={titleId}>{title}</h2>
          <button className="dupd-x" onClick={onClose} aria-label="סגירה">×</button>
        </div>
        {children}
      </div>
    </div>
  )
}
