import { createContext, useContext } from 'react'
import type { Camera, Run, UploadList } from './api'
import { useAll, useApi } from './useQuery'

interface Selection {
  runs: Run[]
  run: Run | null // null: all runs together
  select: (runId: string) => void
}

/** The pipeline run that every page shows. */
export const RunContext = createContext<Selection>({ runs: [], run: null, select: () => {} })
export const useRun = () => useContext(RunContext)

/** Was this camera part of the run? Every camera counts when all runs are shown together. */
export const isInRun = (run: Run | null, camera: string) => !run || run.cameras.includes(camera)

/** Uploaded videos are shown by their file name instead of their camera name. */
export function useCameraLabel() {
  const uploads = useApi<UploadList>('/uploads')
  // With a run ID, it also says when that run stopped before the end of the video.
  return (camera: string, runId?: string) => {
    const upload = uploads.data?.items.find((item) => item.camera_name === camera)
    if (!upload) return camera
    const complete = !runId || (upload.run_id === runId && upload.state === 'finished')
    return `${complete ? '' : 'Incomplete: '}${upload.file_name} (${camera})`
  }
}

/** The cameras to choose from in a filter. */
export function useCameraOptions() {
  const { run } = useRun()
  const cameras = useAll<Camera>('/cameras')
  const label = useCameraLabel()
  return [
    { value: '', label: 'All cameras' },
    ...(cameras.data ?? [])
      .filter((camera) => isInRun(run, camera.name))
      .map((camera) => ({ value: String(camera.id), label: label(camera.name) })),
  ]
}
