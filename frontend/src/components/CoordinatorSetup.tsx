// כניסה ראשונה של מרכזת (R2, #241): לפני מסך הבית היא עוברת על ההגדרה "אילו בקשות המזכירות רשאיות לאשר בשמי".
// פעם אחת בחיי החשבון. הבחירה נשמרת בשרת, ואפשר לשנות אותה אחר כך ב"ההגדרות שלי".
import { useEffect, useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { useApi } from '../hooks'
import { PrefInput, type PrefItem } from '../pages/MySettings'
import { T } from '../texts'
import { Loading, Modal, useAct } from '../ui'

const X = T.coordinatorSetup
const KEY = 'secretary.approve_on_behalf'

export default function CoordinatorSetup() {
  const { me, refresh } = useAuth()
  const needed = !!me?.coordinator_setup_needed
  const act = useAct()
  const { data, error, setData } = useApi<PrefItem[]>(needed ? '/me/coordinator-settings' : null)
  const [value, setValue] = useState<string[]>([])
  useEffect(() => {
    const item = data?.find((x) => x.key === KEY)
    if (item) setValue(item.value ?? [])
  }, [data])
  if (!needed) return null
  const item = data?.find((x) => x.key === KEY)
  const save = async () => {
    const res = await act(() => post<PrefItem[]>('/me/coordinator-settings/onboarding', { values: { [KEY]: value } }), T.mySettings.saved)
    if (res) {
      setData(res)
      await refresh()
    }
  }
  // חלונית שלא נסגרת בלי שמירה: זה שלב חובה בכניסה הראשונה
  return (
    <Modal title={X.title} onClose={() => undefined}>
      {!item ? <Loading error={error} /> : (
        <div className="stack">
          <p>{X.intro}</p>
          <PrefInput it={item} v={value} set={setValue} />
          <div className="faint">{X.later}</div>
          <div className="row"><button className="btn primary" onClick={save}>{X.save}</button></div>
        </div>
      )}
    </Modal>
  )
}
