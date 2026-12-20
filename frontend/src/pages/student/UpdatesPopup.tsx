import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorText, post } from '../../api'
import { apiKey } from '../../hooks'
import { T } from '../../texts'
import { Modal } from '../../ui'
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
    <Modal title={U.title(items.length)} onClose={close}>
      <div className="stack-sm">
        <ul className="stack-sm" style={{ listStyle: 'none', padding: 0, margin: 0, maxHeight: '60vh', overflowY: 'auto' }} aria-label={U.listLabel}>
          {items.map((n) => (
            <li key={n.id} className="note plain" data-kind={n.kind}>
              <span className="tag small-tag">{kindLabel(n.kind)}</span> <b>{n.title}</b>
              {n.body && <div className="faint" style={{ whiteSpace: 'pre-line' }}>{n.body}</div>}
              {n.link && n.link !== '/me' && <button className="btn sm ghost" onClick={() => open(n)}>{U.open}</button>}
            </li>
          ))}
        </ul>
        {err && <div className="note bad" role="alert">{err}</div>}
        <div className="row">
          <button className="btn primary" onClick={accept}>{U.accept}</button>
          <span className="faint">{U.closeHint}</span>
        </div>
      </div>
    </Modal>
  )
}
