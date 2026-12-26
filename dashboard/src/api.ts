// The shapes returned by the FastAPI backend (see app/api/schemas.py).

import type { DrawnZone } from './polygon'

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface Health {
  status: 'ok' | 'unavailable'
  application: string
  database: string
}

export interface Stats {
  cameras: number
  persons: number
  tracks: number
  events: number
  zone_visits: number
  alerts: number
}

export interface Run {
  run_id: string
  started_at: string
  ended_at: string
  tracks: number
  cameras: string[]
}

export interface Camera {
  id: number
  name: string
  source: string
}

export interface Video {
  run_id: string
  camera_name: string
  url: string | null
}

export interface Track {
  run_id: string
  track_id: number
  camera_id: number
  camera_name: string
}

export interface Person {
  id: number
  first_seen_at: string
  last_seen_at: string
  in_view: boolean
  tracks: Track[]
}

export interface Zone {
  id: number | null
  camera_name: string
  name: string
  polygon: [number, number][]
  is_restricted: boolean
  is_active: boolean
  status: 'in_sync' | 'config_changed' | 'config_only' | 'database_only'
}

export interface ZoneVisit {
  id: number
  zone_id: number
  zone_name: string
  camera_id: number
  camera_name: string
  person_id: number
  track_id: number
  entered_at: string
  exited_at: string | null
  duration_seconds: number | null
  alert_id: number | null
}

export type TimelineType = 'camera_entry' | 'zone_entry' | 'alert' | 'zone_exit' | 'camera_exit'

export interface Timeline {
  person: Person
  entry_exit_records: { id: number; duration_seconds: number | null }[]
  zone_visits: ZoneVisit[]
  timeline: { time: string; type: TimelineType; camera_name: string; zone_name: string | null }[]
}

export interface Alert {
  id: number
  triggered_at: string
  camera_name: string
  zone_name: string
  person_id: number
  track_id: number
  snapshot: { id: number; url: string } | null
}

export interface MatchSide {
  person_id: number
  camera_name: string
  track_id: number
  entered_at: string
  exited_at: string
  snapshot_url: string | null
}

export interface Match {
  id: number
  similarity: number
  threshold: number
  travel_seconds: number
  departed: MatchSide
  arrived: MatchSide
}

export interface MatchingSummary {
  routes: { from_camera: string; to_camera: string; min_seconds: number; max_seconds: number }[]
  threshold: number
  tracks: number
  tracks_with_appearance: number
  pairs: number
  pairs_in_time: number
  pairs_alike: number
  best_similarity: number | null
}

export interface ZoneCheck {
  zone: string
  entered: number
  passed_in_front: number
  looks_misplaced: boolean
}

export interface Upload {
  id: string
  file_name: string
  camera_name: string
  size_bytes: number
  duration_seconds: number
  width: number
  height: number
  created_at: string
  state: 'uploaded' | 'starting' | 'processing' | 'finished' | 'failed'
  progress: number
  error: string | null
  run_id: string | null
  zones: DrawnZone[]
  zone_checks: ZoneCheck[] | null
  zones_locked: boolean
}

export interface UploadLimits {
  max_megabytes: number
  max_minutes: number
}

export interface UploadList {
  limits: UploadLimits
  items: Upload[]
}

type Params = Record<string, string | number | null | undefined>

/** Build an API address, leaving out empty parameters. */
export function url(path: string, params: Params = {}): string {
  const query = new URLSearchParams()
  for (const [name, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') query.set(name, String(value))
  }
  const text = query.toString()
  return `/api${path}${text ? `?${text}` : ''}`
}

/** Fetch JSON. Problems become an Error with a message that can be shown to the user. */
export async function getJson<T>(
  address: string,
  signal?: AbortSignal,
  options?: RequestInit,
): Promise<T> {
  let response: Response
  try {
    response = await fetch(address, { ...options, signal })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new Error('Cannot reach the dashboard server. Is "npm run dev" still running?')
  }
  let body: unknown
  try {
    body = await response.json()
  } catch (error) {
    if (signal?.aborted) throw error
    // FastAPI always answers with JSON, so this answer came from the proxy.
    throw new Error('Cannot reach the backend. Start it with: python -m app.main')
  }
  if (!response.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail
    throw new Error(typeof detail === 'string' ? detail : `The request failed (${response.status})`)
  }
  return body as T
}

export const sendJson = <T>(path: string, method: 'PUT' | 'POST' | 'DELETE', body?: unknown): Promise<T> =>
  getJson<T>(url(path), undefined, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

/** Send a video, reporting progress in percent (which fetch cannot do). */
export function sendVideo(file: File, onProgress: (percent: number) => void, signal: AbortSignal) {
  return new Promise<Upload>((resolve, reject) => {
    const request = new XMLHttpRequest()
    request.open('POST', url('/uploads', { file_name: file.name }))
    request.setRequestHeader('Content-Type', 'video/mp4')
    request.responseType = 'json'
    request.upload.onprogress = (event) => onProgress(Math.floor((100 * event.loaded) / event.total))
    request.onload = () => {
      const detail: unknown = request.response?.detail
      if (request.status === 201) resolve(request.response as Upload)
      else if (typeof detail === 'string') reject(new Error(detail))
      else reject(new Error('Cannot reach the backend. Start it with: python -m app.main'))
    }
    // The backend can refuse a video before all of it was sent, which also ends up here.
    request.onerror = () => reject(new Error('The upload was interrupted. Check that the backend is running.'))
    request.onabort = () => reject(new Error('The upload was cancelled'))
    signal.addEventListener('abort', () => request.abort())
    request.send(file)
  })
}

/** Fetch every page of a list. */
export async function getAll<T>(path: string, params: Params, signal?: AbortSignal): Promise<T[]> {
  const items: T[] = []
  for (;;) {
    const address = url(path, { ...params, limit: 200, offset: items.length })
    const page = await getJson<Page<T>>(address, signal)
    items.push(...page.items)
    if (page.items.length === 0 || items.length >= page.total) return items
  }
}
