// @vitest-environment jsdom
// כניסה אחרי יציאה של משתמשת אחרת: הכתובת הישנה לא שלה, אז עוברים לבית בלי הודעת "אין לך הרשאה למסך הזה".
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { AuthCtx, type Me } from './auth'
import Login from './pages/Login'

afterEach(cleanup)

const Where = () => <div data-testid="where">{useLocation().pathname}</div>

function setup(path: string, roles: string[]) {
  const me = { roles, settings: {} } as unknown as Me
  const login = async (_u: string, _p: string, before?: (m: Me) => void) => { before?.(me) }
  const ctx = { me: null, loading: false, firstInYear: false, login, logout: () => {}, refresh: async () => {}, replaceMe: () => {}, has: () => false }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthCtx.Provider value={ctx}>
        <MemoryRouter initialEntries={[path]}><Login /><Where /></MemoryRouter>
      </AuthCtx.Provider>
    </QueryClientProvider>,
  )
  const [user] = screen.getAllByRole('textbox')
  fireEvent.change(user, { target: { value: 'x' } })
  fireEvent.change(document.querySelector('input[type=password]') as HTMLInputElement, { target: { value: 'y' } })
  fireEvent.submit(document.querySelector('form') as HTMLFormElement)
}

describe('כניסה והכתובת שנשארה מהמשתמשת הקודמת', () => {
  it('כתובת של תפקיד אחר: עוברים לשורש', async () => {
    setup('/secretary/today', ['coordinator'])
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/'))
  })
  it('כתובת שמותרת לה: נשארים בה', async () => {
    setup('/board', ['coordinator'])
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.getByTestId('where').textContent).toBe('/board')
  })
})
