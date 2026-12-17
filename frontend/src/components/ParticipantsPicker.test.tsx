// @vitest-environment jsdom
// רשימת משתתפות בטופס האירוע (משימה 018, עסקי §5.1.4): ברירת מחדל כל הקבוצה, הוצאה ידנית,
// והוספה רק מהמועמדות שהשרת מחזיר (תלמידות הקבוצות שבאחריות המרכזת).
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import ParticipantsPicker, { type Candidate } from './ParticipantsPicker'

afterEach(cleanup)

const GROUP = [{ id: 1, full_name: 'אסתי כהן' }, { id: 2, full_name: 'רחל לוי' }, { id: 3, full_name: 'שרה מזרחי' }]
const CANDIDATES: Candidate[] = [
  { student_id: 1, name: 'אסתי כהן', national_id: '1', groups: ['מחשבים'] },
  { student_id: 9, name: 'חיה פרץ', national_id: '300000009', groups: ['גרפיקה'] },
  { student_id: 8, name: 'מלכי גולד', national_id: '300000008', groups: ['גרפיקה'] },
]

let last = { exclude: [] as number[], add: [] as number[] }

function Harness({ exclude: ex0 = [], add: add0 = [] }: { exclude?: number[]; add?: number[] }) {
  const [exclude, setExclude] = useState<number[]>(ex0)
  const [add, setAdd] = useState<number[]>(add0)
  last = { exclude, add }
  return <ParticipantsPicker groupStudents={GROUP} candidates={CANDIDATES} exclude={exclude} add={add}
    onExclude={setExclude} onAdd={setAdd} />
}

describe('רשימת משתתפות בטופס', () => {
  it('ברירת המחדל היא כל הקבוצה', () => {
    render(<Harness />)
    expect(screen.getByText(/3 מתוך 3 תלמידות הקבוצה/)).toBeTruthy()
  })

  it('הורדת סימון מוציאה תלמידה ומסמנת אותה "הוצאה ידנית"', () => {
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: /עריכת הרשימה/ }))
    fireEvent.click(screen.getByLabelText('רחל לוי'))
    expect(last.exclude).toEqual([2])
    expect(screen.getByText(/2 מתוך 3/)).toBeTruthy()
    expect(screen.getByText('אחת הוצאה ידנית')).toBeTruthy()
    expect(screen.getAllByText('הוצאה ידנית').length).toBeGreaterThan(0)
  })

  it('מוסיפים רק מהמועמדות, ותלמידה מהקבוצה לא מוצעת שוב', () => {
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: /עריכת הרשימה/ }))
    expect(screen.queryByLabelText('אסתי כהן (מחשבים)')).toBeNull()
    fireEvent.click(screen.getByLabelText('חיה פרץ (גרפיקה)'))
    expect(last.add).toEqual([9])
    expect(screen.getByText('אחת נוספה ידנית')).toBeTruthy()
  })

  it('חיפוש מסנן את המועמדות', () => {
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: /עריכת הרשימה/ }))
    fireEvent.change(screen.getByPlaceholderText('חיפוש לפי שם או ת״ז'), { target: { value: 'מלכי' } })
    expect(screen.queryByLabelText('חיה פרץ (גרפיקה)')).toBeNull()
    expect(screen.getByLabelText('מלכי גולד (גרפיקה)')).toBeTruthy()
  })

  it('בעריכה מוצגות ההוצאות וההוספות הקיימות', () => {
    render(<Harness exclude={[3]} add={[8]} />)
    expect(screen.getByText(/2 מתוך 3/)).toBeTruthy()
    expect(screen.getByText('אחת נוספה ידנית')).toBeTruthy()
  })
})
