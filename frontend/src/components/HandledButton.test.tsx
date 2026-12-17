// @vitest-environment jsdom
// "טופל" על התראה שדורשת טיפול (משימה 015, החלטה 144): נפרד מ"נקראה".
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

const post = vi.fn(async () => ({ ok: true }))
vi.mock('../api', () => ({ post: (...a: unknown[]) => post(...(a as [])) }))

import { HandledButton } from './HandledButton'

afterEach(() => { cleanup(); post.mockClear() })

describe('כפתור "טופל"', () => {
  it('לא מוצג בהתראה שלא דורשת טיפול', () => {
    const { container } = render(<HandledButton id={1} needsAction={false} handledAt={null} onDone={() => {}} />)
    expect(container.textContent).toBe('')
  })

  it('שולח לנקודת הקצה של בעלת ההתראה ומרענן', async () => {
    const done = vi.fn()
    render(<HandledButton id={7} needsAction handledAt={null} onDone={done} />)
    fireEvent.click(screen.getByRole('button', { name: 'טופל' }))
    await waitFor(() => expect(done).toHaveBeenCalled())
    expect(post).toHaveBeenCalledWith('/me/notifications/7/handled')
  })

  it('התראה שכבר טופלה מציגה תגית ולא כפתור', () => {
    render(<HandledButton id={7} needsAction handledAt="2026-12-17T08:00:00" onDone={() => {}} />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText('טופל ✓')).toBeTruthy()
  })
})
