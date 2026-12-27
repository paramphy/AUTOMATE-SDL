import { Activity, AlertCircle, Database, FolderOpen, Gauge, LockKeyhole, RefreshCw, Server, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from './api'
import type { NomadManifestRecord, NomadManifestSummary, NomadServerHealth } from './types'
import './workspace-pages.css'

const stationRows = [
  { machine: 'DEPOSITION-PC', name: 'Deposition PC', instruments: 'SPUTTERING' },
  { machine: 'SULFURIZATION-PC', name: 'Sulfurization PC', instruments: 'SULFURIZATION · THORCAM' },
  { machine: 'HYPERSPECTRAL-PC', name: 'Hyperspectral PC', instruments: 'HYPERSPECTRAL' },
  { machine: 'SHEET-RESISTANCE-PC', name: 'Sheet Resistance PC', instruments: 'SHEET_RESISTANCE' },
  { machine: 'SEM-EDS-PC', name: 'SEM-EDS PC', instruments: 'SEM_EDS' },
  { machine: 'DEMO-PC', name: 'Demo Machine', instruments: 'DEMO-INSTRUMENT · DEMO-INSTRUMENT-A · DEMO-INSTRUMENT-B' },
  { machine: 'SIMULATION-PC', name: 'Simulation Machine', instruments: 'THERMODYNAMIC_DATABASE_GENERATOR' },
]

const techniqueRoutes = [
  ['Sputtering', 'DEPOSITION-PC'],
  ['Sulfurization', 'SULFURIZATION-PC'],
  ['Hyperspectral', 'HYPERSPECTRAL-PC'],
  ['Sheet resistance', 'SHEET-RESISTANCE-PC'],
  ['SEM-EDS', 'SEM-EDS-PC'],
  ['ThorCam', 'SULFURIZATION-PC'],
  ['Demo measurement / analysis', 'DEMO-PC'],
  ['Thermodynamic database generation', 'SIMULATION-PC'],
]

function ReadOnlyTag() {
  return <span className="workspace-readonly"><LockKeyhole size={13} /> Read only</span>
}

function SettingsCard({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="workspace-card">
      <div className="workspace-card-heading">
        <span className="workspace-card-icon">{icon}</span>
        <h3>{title}</h3>
      </div>
      {children}
    </section>
  )
}

function SettingValue({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="workspace-setting">
      <span>{label}</span>
      <strong className={mono ? 'mono' : undefined}>{value}</strong>
    </div>
  )
}

export function SettingsPage() {
  return (
    <div className="workspace-page">
      <div className="workspace-page-heading">
        <div>
          <span className="workspace-eyebrow">APPLICATION CONFIGURATION</span>
          <h2>Settings</h2>
          <p>Read-only overview of the configuration used by this AUTOMATE SDL installation.</p>
        </div>
        <ReadOnlyTag />
      </div>

      <div className="workspace-settings-grid">
        <SettingsCard icon={<Settings2 size={17} />} title="Application">
          <div className="workspace-setting-list">
            <SettingValue label="Application" value="AUTOMATE SDL" />
            <SettingValue label="Version" value="0.5.0" />
            <SettingValue label="Database" value="SQLite" />
            <SettingValue label="Configuration file" value="backend/config/orchestration_config.yaml" mono />
          </div>
        </SettingsCard>

        <SettingsCard icon={<FolderOpen size={17} />} title="Storage locations">
          <div className="workspace-setting-list">
            <SettingValue label="Shared root" value={String.raw`\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL\Orchestration`} mono />
            <SettingValue label="Campaign Manager root" value={String.raw`\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL\SDL Plans`} mono />
            <SettingValue label="Experiment outputs" value="shared_root/data/<EXPERIMENT_ID>" mono />
            <SettingValue label="Local database" value="backend/data/sdl_control.db" mono />
          </div>
          <div className="workspace-folder-list">
            <span>Shared folders</span>
            <div>
              {['experiments/', 'instructions/', 'status/', 'heartbeat/', 'data/'].map(folder => (
                <code key={folder}>{folder}</code>
              ))}
            </div>
          </div>
        </SettingsCard>

        <SettingsCard icon={<Gauge size={17} />} title="Runtime settings">
          <div className="workspace-setting-list">
            <SettingValue label="Orchestration monitor interval" value="2 seconds" />
            <SettingValue label="Heartbeat stale threshold" value="45 seconds" />
            <SettingValue label="Demo mode" value="Enabled" />
          </div>
        </SettingsCard>

        <SettingsCard icon={<Server size={17} />} title="Registered stations and instruments">
          <div className="workspace-table-wrap">
            <table className="workspace-table">
              <thead><tr><th>Station</th><th>Machine ID</th><th>Registered instruments</th></tr></thead>
              <tbody>
                {stationRows.map(row => (
                  <tr key={row.machine}>
                    <td>{row.name}</td>
                    <td><code>{row.machine}</code></td>
                    <td>{row.instruments}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SettingsCard>
      </div>

      <SettingsCard icon={<Activity size={17} />} title="Technique routing">
        <p className="workspace-card-description">Experiment techniques are assigned to the following stations.</p>
        <div className="workspace-routes">
          {techniqueRoutes.map(([technique, station]) => (
            <div className="workspace-route" key={technique}>
              <span>{technique}</span>
              <b>{station}</b>
            </div>
          ))}
        </div>
      </SettingsCard>

      <p className="workspace-footnote">This page does not change application settings. Configuration is maintained in the YAML file shown above and is loaded when the backend starts.</p>
    </div>
  )
}

function formatDate(value?: string | null) {
  if (!value) return '—'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? '—' : parsed.toLocaleString()
}

function displayStatus(value?: string | null) {
  return String(value || 'unknown').replace(/_/g, ' ').toLowerCase()
}

function statusTone(value?: string | null) {
  const state = String(value || '').toLowerCase()
  if (['uploaded', 'processed', 'success', 'completed', 'online'].includes(state)) return 'good'
  if (['in_progress', 'created', 'uploading', 'processing', 'authentication_required'].includes(state)) return 'warning'
  if (['error', 'failed', 'offline', 'invalid', 'http_error'].includes(state)) return 'bad'
  return 'neutral'
}

function DataStatus({ value }: { value?: string | null }) {
  return <span className={`workspace-data-status ${statusTone(value)}`}>{displayStatus(value)}</span>
}

function BooleanStatus({ value }: { value?: boolean | null }) {
  return <span className="workspace-manifest-boolean">{value === undefined ? '—' : value ? 'Yes' : 'No'}</span>
}

export function DataPage() {
  const [records, setRecords] = useState<NomadManifestRecord[]>([])
  const [summary, setSummary] = useState<NomadManifestSummary | null>(null)
  const [dataDirectory, setDataDirectory] = useState('')
  const [serverHealth, setServerHealth] = useState<NomadServerHealth | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [healthError, setHealthError] = useState('')

  const loadData = useCallback(async () => {
    setLoading(true)
    setError('')
    setHealthError('')
    const [manifestResult, healthResult] = await Promise.allSettled([
      api.nomadManifests(),
      api.nomadHealth(),
    ])

    if (manifestResult.status === 'fulfilled') {
      setRecords(manifestResult.value.experiments)
      setSummary(manifestResult.value.summary)
      setDataDirectory(manifestResult.value.data_directory)
    } else {
      setError(manifestResult.reason instanceof Error ? manifestResult.reason.message : 'Could not read experiment manifests.')
    }

    if (healthResult.status === 'fulfilled') {
      setServerHealth(healthResult.value)
    } else {
      setHealthError(healthResult.reason instanceof Error ? healthResult.reason.message : 'Could not check NOMAD server.')
    }
    setLoading(false)
  }, [])

  useEffect(() => {
    void loadData()
    const timer = window.setInterval(() => void loadData(), 60000)
    return () => window.clearInterval(timer)
  }, [loadData])

  return (
    <div className="workspace-page">
      <div className="workspace-page-heading">
        <div>
          <span className="workspace-eyebrow">DATA AND FILES</span>
          <h2>NOMAD uploads</h2>
          <p>Upload status read from experiment manifests.</p>
        </div>
        <div className="workspace-data-toolbar">
          <ReadOnlyTag />
          <button type="button" className="workspace-data-refresh" disabled={loading} onClick={() => void loadData()}>
            <RefreshCw size={13} className={loading ? 'spinning' : ''} /> Refresh
          </button>
        </div>
      </div>

      <section className="workspace-card workspace-server-health">
        <div>
          <span className="workspace-eyebrow">NOMAD SERVER</span>
          <div className="workspace-server-state">
            {serverHealth
              ? <DataStatus value={serverHealth.status} />
              : <DataStatus value={healthError ? 'offline' : 'checking'} />}
            {serverHealth && <span>{serverHealth.server_alive === true ? 'Server reachable.' : serverHealth.server_alive === false ? 'Server not reachable.' : ''} {serverHealth.message}</span>}
            {healthError && <span>{healthError}</span>}
          </div>
        </div>
        <small>
          {serverHealth
            ? `Last checked ${formatDate(serverHealth.checked_at)} · ${serverHealth.latency_ms ?? '—'} ms`
            : 'Checking server…'}
        </small>
      </section>

      {summary && (
        <div className="workspace-data-stats">
          <div className="workspace-data-stat"><span>Campaigns</span><strong>{summary.campaigns}</strong></div>
          <div className="workspace-data-stat"><span>Experiments</span><strong>{summary.total}</strong></div>
          <div className="workspace-data-stat"><span>Uploaded</span><strong>{summary.uploaded}</strong></div>
          <div className="workspace-data-stat"><span>In progress</span><strong>{summary.in_progress}</strong><small>{summary.upload_ids_in_progress} active upload IDs</small></div>
          <div className="workspace-data-stat"><span>Errors</span><strong>{summary.errors}</strong></div>
        </div>
      )}

      {dataDirectory && <p className="workspace-footnote"><code>{dataDirectory}</code></p>}
      {error && <div className="workspace-data-error"><AlertCircle size={14} />{error}</div>}
      {loading && !records.length && <div className="workspace-data-empty">Reading experiment manifests…</div>}
      {!loading && !error && !records.length && <div className="workspace-data-empty">No experiment folders found.</div>}

      <section className="workspace-card workspace-manifest-list">
        <div className="workspace-manifest-list-heading"><h3>Experiments</h3><span>{records.length} found</span></div>
        <div className="workspace-table-wrap">
          <table className="workspace-table workspace-manifest-table">
            <thead><tr><th>Experiment</th><th>Upload ID</th><th>Upload</th><th>Processing</th><th>Error</th><th>Details</th></tr></thead>
            <tbody>
              {records.map(record => {
                const manifest = record.manifest
                const nomad = manifest?.nomad
                const measurements = manifest?.measurements || {}
                const measurementNames = [...new Set([
                  ...(manifest?.expected_measurements || []),
                  ...Object.keys(measurements),
                ])]
                return (
                  <tr key={record.folder_name}>
                    <td><b>{record.experiment_id}</b><small>{manifest?.experiment_uuid || record.folder_name}</small></td>
                    <td><code>{nomad?.upload_id || '—'}</code></td>
                    <td><DataStatus value={record.upload_state} /></td>
                    <td><DataStatus value={nomad?.processing_status} /></td>
                    <td className="workspace-manifest-error">{record.errors?.join('; ') || '—'}</td>
                    <td>
                      <details className="workspace-measurement-details">
                        <summary>{measurementNames.length} measurements</summary>
                        <div className="workspace-table-wrap">
                          <table className="workspace-table workspace-measurement-table">
                            <thead><tr><th>Measurement</th><th>Detected</th><th>Uploaded</th><th>Processed</th><th>Status</th><th>Entry ID</th><th>Error</th></tr></thead>
                            <tbody>
                              {measurementNames.map(name => {
                                const item = measurements[name]
                                return (
                                  <tr key={name}>
                                    <td>{name}</td>
                                    <td><BooleanStatus value={item?.detected} /></td>
                                    <td><BooleanStatus value={item?.uploaded} /></td>
                                    <td><BooleanStatus value={item?.processed} /></td>
                                    <td><DataStatus value={item?.upload_status} /></td>
                                    <td><code>{item?.entry_id || '—'}</code></td>
                                    <td>{item?.upload_error || '—'}</td>
                                  </tr>
                                )
                              })}
                              {!measurementNames.length && <tr><td colSpan={7}>No measurement records.</td></tr>}
                            </tbody>
                          </table>
                        </div>
                        {record.workflow_outputs?.length > 0 && (
                          <details className="workspace-measurement-details workspace-workflow-details">
                            <summary>{record.workflow_outputs.length} workflow outputs, including deposition</summary>
                            <div className="workspace-table-wrap">
                              <table className="workspace-table workspace-measurement-table">
                                <thead><tr><th>Workflow step</th><th>Output folder</th><th>Files</th><th>Started</th><th>Stopped</th><th>Done</th></tr></thead>
                                <tbody>
                                  {record.workflow_outputs.map(output => (
                                    <tr key={output.step_id}>
                                      <td>{output.name}</td>
                                      <td><code>{output.output_directory || '—'}</code></td>
                                      <td>{output.file_count ?? '—'}</td>
                                      <td><BooleanStatus value={output.started} /></td>
                                      <td><BooleanStatus value={output.stopped} /></td>
                                      <td><BooleanStatus value={output.done} /></td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                            <p className="workspace-footnote">Workflow flags come from experiment_progress.yaml. File counts include direct files in each technique folder. These are local output details, not NOMAD upload states.</p>
                          </details>
                        )}
                      </details>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {!loading && !error && !records.length && <div className="workspace-data-empty">No experiment folders found.</div>}
        </div>
      </section>
      <p className="workspace-footnote">Manifest and server checks are read-only. NOMAD server status is checked with <code>GET /info</code> every minute.</p>
    </div>
  )
}
