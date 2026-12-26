import { createContext, useContext, useEffect, useState } from 'react'
import { getAll, getJson, url } from './api'

/** Changing number that makes every query load again. */
export const RefreshContext = createContext<{ version: number; refresh: () => void }>({
  version: 0,
  refresh: () => {},
})

export interface Query<T> {
  data?: T // kept from the previous request while a new one is loading
  error?: string
  loading: boolean
}

/** Load data whenever the key changes. A key of null loads nothing. */
function useLoad<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>): Query<T> {
  const { version } = useContext(RefreshContext)
  const [result, setResult] = useState<{ request?: string; data?: T; error?: string }>({})
  const request = `${version} ${key}`

  useEffect(() => {
    if (key === null) return
    const controller = new AbortController()
    load(controller.signal).then(
      (data) => !controller.signal.aborted && setResult({ request, data }),
      (error: unknown) => {
        if (controller.signal.aborted) return
        setResult({ request, error: error instanceof Error ? error.message : String(error) })
      },
    )
    return () => controller.abort()
    // "load" is a new function on every render; the key describes what it loads.
  }, [request])

  if (key === null) return { loading: false }
  return { data: result.data, error: result.error, loading: result.request !== request }
}

type Params = Parameters<typeof url>[1]

export function useApi<T>(path: string | null, params?: Params): Query<T> {
  const address = path === null ? null : url(path, params)
  return useLoad<T>(address, (signal) => getJson<T>(address!, signal))
}

export function useAll<T>(path: string | null, params: Params = {}): Query<T[]> {
  const address = path === null ? null : url(path, params)
  return useLoad<T[]>(address && `all ${address}`, (signal) => getAll<T>(path!, params, signal))
}
