import { useEffect, useState } from 'react'
import type { Alert, Page } from '../api'
import { AlertTable } from '../components/AlertTable'
import { Card, Icon, Loaded, Pager, Select } from '../components/ui'
import { useCameraOptions, useRun } from '../runs'
import { useApi } from '../useQuery'

const LIMIT = 10

export function Alerts() {
  const { run } = useRun()
  const [camera, setCamera] = useState('')
  const [offset, setOffset] = useState(0)
  const cameraOptions = useCameraOptions()
  useEffect(() => setCamera(''), [run?.run_id])
  useEffect(() => setOffset(0), [run?.run_id, camera])
  const alerts = useApi<Page<Alert>>('/alerts', { run_id: run?.run_id, camera_id: camera, limit: LIMIT, offset })

  return (
    <>
      <div className="filters">
        <Select
          label="Camera"
          value={camera}
          onChange={setCamera}
          options={cameraOptions}
        />
      </div>
      {!!alerts.data?.total && (
        <div className="alert-banner">
          <Icon name="alert" />
          <span>
            <strong>
              {alerts.data.total} restricted-area {alerts.data.total === 1 ? 'alert' : 'alerts'}
            </strong>{' '}
            {run ? 'in this run' : 'in all runs together'}
          </span>
        </div>
      )}
      <Card title="Alerts" note="One for each time a track enters a restricted zone. This does not say who the person is or whether they are allowed there">
        <Loaded query={alerts}>
          {(data) => (
            <>
              <AlertTable alerts={data.items} />
              <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  )
}
