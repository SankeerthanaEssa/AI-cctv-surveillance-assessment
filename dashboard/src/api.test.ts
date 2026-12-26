import { afterEach, expect, it, vi } from 'vitest'
import { getAll, getJson, sendJson, url } from './api'

const answer = (body: string, status = 200) => vi.fn(async () => new Response(body, { status }))

afterEach(() => vi.unstubAllGlobals())

it('leaves empty parameters out of the address', () => {
  expect(url('/persons', { run_id: undefined, camera_id: '', limit: 20, offset: 0 })).toBe(
    '/api/persons?limit=20&offset=0',
  )
  expect(url('/stats')).toBe('/api/stats')
})

it('shows the reason given by the backend', async () => {
  vi.stubGlobal('fetch', answer('{"detail": "The database is unavailable"}', 503))
  await expect(getJson('/api/stats')).rejects.toThrow('The database is unavailable')
})

it('handles validation errors, which have no plain text', async () => {
  vi.stubGlobal('fetch', answer('{"detail": [{"msg": "bad"}]}', 422))
  await expect(getJson('/api/stats')).rejects.toThrow('The request failed (422)')
})

it('explains that the backend is not running', async () => {
  vi.stubGlobal('fetch', answer('', 500))
  await expect(getJson('/api/stats')).rejects.toThrow('python -m app.main')
})

it('deletes only the given upload, and shows why it was refused', async () => {
  const fetcher = answer('{"id": "abc"}')
  vi.stubGlobal('fetch', fetcher)
  await sendJson('/uploads/abc', 'DELETE')
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher).toHaveBeenCalledWith('/api/uploads/abc', expect.objectContaining({ method: 'DELETE' }))
  vi.stubGlobal('fetch', answer('{"detail": "Wait until processing is finished"}', 409))
  await expect(sendJson('/uploads/abc', 'DELETE')).rejects.toThrow('Wait until processing')
})

it('reads all pages of a list', async () => {
  const all = Array.from({ length: 450 }, (_, index) => index)
  const fetcher = vi.fn(async (address: string) => {
    const offset = Number(new URLSearchParams(address.split('?')[1]).get('offset'))
    return Response.json({ items: all.slice(offset, offset + 200), total: 450 })
  })
  vi.stubGlobal('fetch', fetcher)
  expect(await getAll('/persons', {})).toEqual(all)
  expect(fetcher).toHaveBeenCalledTimes(3)
})
