import { Activity, AlertCircle, Database, FolderOpen, Gauge, LockKeyhole, RefreshCw, Server, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from './api'
import type { NomadManifestRecord } from './types'
import './workspace-pages.css'

const stationRows = [
  { machine: 'DEPOSITION-PC', name: 'Deposition PC', instruments: 'SPUTTERING' },
  { machine: 'SULFURIZATION-PC', name: 'Sulfurization PC', instruments: 'SULFURIZATION · THORCAM' },
  { machine: 'HYPERSPECTRAL-PC', name: 'Hyperspectral PC', instruments: 'HYPERSPECTRAL' },
  { machine: 'RAMAN-PC', name: 'Raman PC', instruments: 'RAMAN' },
  { machine: 'SHEET-RESISTANCE-PC', name: 'Sheet Resistance PC', instruments: 'SHEET_RESISTANCE' },
  { machine: 'XRD-PC', name: 'XRD PC', instruments: 'XRD' },
  { machine: 'SEM-EDS-PC', name: 'SEM-EDS PC', instruments: 'SEM_EDS' },
  { machine: 'PROFILOMETRY-PC', name: 'Profilometry PC', instruments: 'PROFILOMETRY' },
  { machine: 'DEMO-PC', name: 'Demo Machine', instruments: 'DEMO-INSTRUMENT' },
  { machine: 'SIMULATION-PC', name: 'Simulation Machine', instruments: 'THERMODYNAMIC_DATABASE_GENERATOR' },
]

const techniqueRoutes = [
  ['Sputtering', 'DEPOSITION-PC'],
  ['Sulfurization', 'SULFURIZATION-PC'],
  ['Hyperspectral', 'HYPERSPECTRAL-PC'],
  ['Sheet resistance', 'SHEET-RESISTANCE-PC'],
  ['XRD', 'XRD-PC'],
  ['Raman', 'RAMAN-PC'],
  ['SEM-EDS', 'SEM-EDS-PC'],
  ['Profilometry', 'PROFILOMETRY-PC'],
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
  return String(value || 'unknown').replace(/_/g, ' ')
}

function statusTone(value?: string | null) {
  const state = String(value || '').toLowerCase()
  if (['uploaded', 'processed', 'success', 'completed'].includes(state)) return 'good'
  if (['failed', 'error', 'invalid'].includes(state)) return 'bad'
  if (['uploading', 'processing', 'pending'].includes(state)) return 'warning'
  return 'neutral'
}

function DataStatus({ value }: { value?: string | null }) {
  return <span className={`workspace-data-status ${statusTone(value)}`}>{displayStatus(value)}</span>
}

function BooleanStatus({ value }: { value?: boolean }) {
  return <span className="workspace-manifest-boolean">{value === undefined ? '—' : value ? 'Yes' : 'No'}</span>
}

export function DataPage() {
  const [records, setRecords] = useState<NomadManifestRecord[]>([])
  const [dataDirectory, setDataDirectory] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadManifests = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await api.nomadManifests()
      setRecords(result.experiments)
      setDataDirectory(result.data_directory)
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : 'Could not read experiment manifests.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadManifests()
  }, [loadManifests])

  return (
    <div className="workspace-page">
      <div className="workspace-page-heading">
        <div>
          <span className="workspace-eyebrow">DATA AND FILES</span>
          <h2>NOMAD upload status</h2>
          <p>Read-only status from each experiment's root experiment_manifest.json file.</p>
        </div>
        <div className="workspace-data-toolbar">
          <ReadOnlyTag />
          <button type="button" className="workspace-data-refresh" disabled={loading} onClick={() => void loadManifests()}>
            <RefreshCw size={13} className={loading ? 'spinning' : ''} /> Refresh
          </button>
        </div>
      </div>

      {dataDirectory && <p className="workspace-footnote"><code>{dataDirectory}</code></p>}
      {error && <div className="workspace-data-error"><AlertCircle size={14} />{error}</div>}
      {loading && !records.length && <div className="workspace-data-empty">Reading experiment manifests…</div>}
      {!loading && !error && !records.length && <div className="workspace-data-empty">No experiment folders found.</div>}

      <div className="workspace-manifest-list">
        {records.map(record => {
          const manifest = record.manifest
          const nomad = manifest?.nomad
          const measurements = manifest?.measurements || {}
          const measurementNames = [...new Set([
            ...(manifest?.expected_measurements || []),
            ...Object.keys(measurements),
          ])]

          return (
            <section className="workspace-card workspace-manifest-card" key={record.folder_name}>
              <div className="workspace-manifest-heading">
                <div>
                  <span className="workspace-eyebrow">{record.folder_name}</span>
                  <h3>{record.experiment_id}</h3>
                  {manifest?.experiment_uuid && <small>{manifest.experiment_uuid}</small>}
                </div>
                <DataStatus value={record.manifest_status} />
              </div>

              {record.manifest_error && <div className="workspace-data-error"><AlertCircle size={14} />{record.manifest_error}</div>}

              {manifest && (
                <>
                  <div className="workspace-manifest-summary">
                    <div><span>NOMAD upload</span><DataStatus value={nomad?.upload_status} /></div>
                    <div><span>Processing</span><DataStatus value={nomad?.processing_status} /></div>
                    <div><span>Experiment status</span><DataStatus value={manifest.experiment_status} /></div>
                    <div><span>Upload ID</span><code>{nomad?.upload_id || '—'}</code></div>
                    <div><span>Last upload attempt</span><strong>{formatDate(nomad?.last_upload_attempt)}</strong></div>
                    <div><span>Manifest updated</span><strong>{formatDate(manifest.updated_at)}</strong></div>
                  </div>

                  {nomad?.upload_error && <div className="workspace-data-error"><AlertCircle size={14} />{nomad.upload_error}</div>}

                  <div className="workspace-manifest-measurements">
                    <h4>Measurements</h4>
                    <div className="workspace-table-wrap">
                      <table className="workspace-table">
                        <thead>
                          <tr>
                            <th>Measurement</th><th>Detected</th><th>Uploaded</th><th>Processed</th>
                            <th>Upload status</th><th>Archive</th><th>Files</th><th>Entry ID</th><th>Last uploaded</th><th>Error</th>
                          </tr>
                        </thead>
                        <tbody>
                          {measurementNames.map(name => {
                            const measurement = measurements[name]
                            return (
                              <tr key={name}>
                                <td>{name}</td>
                                <td><BooleanStatus value={measurement?.detected} /></td>
                                <td><BooleanStatus value={measurement?.uploaded} /></td>
                                <td><BooleanStatus value={measurement?.processed} /></td>
                                <td><DataStatus value={measurement?.upload_status} /></td>
                                <td>{measurement?.archive_status || '—'}{measurement?.archive_path && <small><code>{measurement.archive_path}</code></small>}</td>
                                <td>{measurement?.source_file_count ?? '—'}</td>
                                <td><code>{measurement?.entry_id || '—'}</code></td>
                                <td>{formatDate(measurement?.last_uploaded)}</td>
                                <td>{measurement?.upload_error || '—'}</td>
                              </tr>
                            )
                          })}
                          {!measurementNames.length && <tr><td colSpan={10}>No measurement records in this manifest.</td></tr>}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </section>
          )
        })}
      </div>
      <p className="workspace-footnote">This page only reads manifest files. It does not query NOMAD, SQLite, or modify experiment data.</p>
    </div>
  )
}
