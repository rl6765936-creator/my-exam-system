// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import FileUpload, { MAX_UPLOAD_MB, checkFile } from './FileUpload'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const file = (name: string, size = 10) => new File([new Uint8Array(size)], name)

describe('checkFile', () => {
  it('מקבל PDF, DOCX, XLSX ותמונות', () => {
    for (const n of ['a.pdf', 'b.DOCX', 'c.xlsx', 'd.png', 'e.jpg']) expect(checkFile(file(n))).toBeNull()
  })
  it('דוחה סוג אחר, קובץ ריק וקובץ גדול מדי', () => {
    expect(checkFile(file('a.exe'))).toBe(T.files.badType)
    expect(checkFile(file('a.doc'))).toBe(T.files.badType)
    expect(checkFile(file('a.pdf', 0))).toBe(T.files.empty)
    const big = file('a.pdf')
    Object.defineProperty(big, 'size', { value: MAX_UPLOAD_MB * 1024 * 1024 + 1 })
    expect(checkFile(big)).toBe(T.files.tooBig(MAX_UPLOAD_MB))
  })
  it('אפשר לצמצם את רשימת הסוגים', () => {
    expect(checkFile(file('a.png'), ['.pdf'])).toBe(T.files.badType)
  })
})

describe('FileUpload', () => {
  const setup = (onUploaded = vi.fn()) => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, headers: new Headers({ 'content-type': 'application/json' }), json: async () => ({ id: 7, name: 'a.pdf' }) })
    vi.stubGlobal('fetch', fetchMock)
    const { container } = render(<ToastProvider><FileUpload path="/events/1/files" onUploaded={onUploaded} /></ToastProvider>)
    const input = container.querySelector('input[type=file]') as HTMLInputElement
    return { fetchMock, input, onUploaded }
  }

  it('שולח את הקובץ לנתיב ומחזיר את התשובה', async () => {
    const { fetchMock, input, onUploaded } = setup()
    fireEvent.change(input, { target: { files: [file('a.pdf')] } })
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith({ id: 7, name: 'a.pdf' }))
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/events\/1\/files$/)
    expect(fetchMock.mock.calls[0][1].body).toBeInstanceOf(FormData)
  })

  it('קובץ מסוג לא נתמך לא נשלח לשרת', async () => {
    const { fetchMock, input } = setup()
    fireEvent.change(input, { target: { files: [file('a.exe')] } })
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
