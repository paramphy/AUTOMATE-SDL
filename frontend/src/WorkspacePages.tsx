import { Activity, AlertCircle, CheckCircle2, Clock3, Database, FolderOpen, Gauge, LockKeyhole, RefreshCw, Search, Server, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from './api'
import type { DataOverview, NomadHealth } from './types'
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

type DataTab = 'database' | 'nomad'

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
  if (state === 'completed' || state === 'online') return 'good'
  if (['running', 'needs_attention', 'authentication_required', 'rate_limited'].includes(state)) return 'warning'
  if (['failed', 'unavailable', 'unhealthy', 'invalid_configuration'].includes(state)) return 'bad'
  return 'neutral'
}

function DataStatus({ value }: { value: string }) {
  return <span className={`workspace-data-status ${statusTone(value)}`}>{displayStatus(value)}</span>
}

export function DataPage() {
  const [tab, setTab] = useState<DataTab>('database')
  const [overview, setOverview] = useState<DataOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [dataError, setDataError] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [nomad, setNomad] = useState<NomadHealth | null>(null)
  const [nomadLoading, setNomadLoading] = useState(false)
  const [nomadError, setNomadError] = useState('')

  const loadData = useCallback(async () => {
    setLoading(true)
    setDataError('')
    try {
      setOverview(await api.dataOverview(offset, 25, search))
    } catch (error) {
      setDataError(error instanceof Error ? error.message : 'Could not read the local database.')
    } finally {
      setLoading(false)
    }
  }, [offset, search])

  const checkNomad = useCallback(async () => {
    setNomadLoading(true)
    setNomadError('')
    try {
      setNomad(await api.nomadHealth())
    } catch (error) {
      setNomadError(error instanceof Error ? error.message : 'Could not check NOMAD connectivity.')
    } finally {
      setNomadLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadData()
    const timer = window.setInterval(() => void loadData(), 30000)
    return () => window.clearInterval(timer)
  }, [loadData])

  useEffect(() => {
    if (tab !== 'nomad') return
    void checkNomad()
    const timer = window.setInterval(() => void checkNomad(), 60000)
    return () => window.clearInterval(timer)
  }, [tab, checkNomad])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setOffset(0)
      setSearch(searchInput.trim())
    }, 300)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  const summary = overview?.summary
  const records = overview?.experiments
  const pages = records ? Math.max(1, Math.ceil(records.total / records.limit)) : 1
  const currentPage = records ? Math.floor(records.offset / records.limit) + 1 : 1

  return (
    <div className="workspace-page">
      <div className="workspace-page-heading">
        <div>
          <span className="workspace-eyebrow">DATA CATALOGUE</span>
          <h2>Data</h2>
          <p>Read-only view of the local experiment database and NOMAD API connectivity.</p>
        </div>
        <ReadOnlyTag />
      </div>

      <div className="workspace-tabs" role="tablist" aria-label="Data views">
        <button type="button" role="tab" aria-selected={tab === 'database'} className={tab === 'database' ? 'active' : ''} onClick={() => setTab('database')}>
          <Database size={14} /> Local database
        </button>
        <button type="button" role="tab" aria-selected={tab === 'nomad'} className={tab === 'nomad' ? 'active' : ''} onClick={() => setTab('nomad')}>
          <Server size={14} /> NOMAD
        </button>
      </div>

      {tab === 'database' && (
        <>
          <div className="workspace-data-stats">
            <div className="workspace-data-stat"><span>Campaigns</span><strong>{summary?.campaigns ?? '—'}</strong></div>
            <div className="workspace-data-stat"><span>Experiments</span><strong>{summary?.experiments ?? '—'}</strong></div>
            <div className="workspace-data-stat"><span>Completed</span><strong>{summary?.completed ?? '—'}</strong></div>
            <div className="workspace-data-stat"><span>Running / attention</span><strong>{summary ? `${summary.running} / ${summary.needs_attention}` : '—'}</strong></div>
          </div>

          <SettingsCard icon={<Database size={17} />} title="Campaign records">
            <p className="workspace-card-description">Campaign and execution-run relationships stored in SQLite.</p>
            <div className="workspace-table-wrap">
              <table className="workspace-table">
                <thead><tr><th>Campaign</th><th>Source campaign ID</th><th>Run</th><th>Experiments</th><th>Completed</th><th>Status</th></tr></thead>
                <tbody>
                  {(overview?.campaigns || []).map(campaign => (
                    <tr key={campaign.id}>
                      <td>{campaign.name}<small>{campaign.campaign_id}</small></td>
                      <td><code>{campaign.source_campaign_id}</code></td>
                      <td>{campaign.run_number}</td>
                      <td>{campaign.experiment_count}</td>
                      <td>{campaign.completed_count}</td>
                      <td><DataStatus value={campaign.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!loading && !dataError && !(overview?.campaigns.length) && <div className="workspace-data-empty">No campaign records are stored in SQLite.</div>}
            </div>
          </SettingsCard>

          <SettingsCard icon={<Activity size={17} />} title="Experiment records">
            <div className="workspace-data-toolbar">
              <label className="workspace-data-search">
                <Search size={14} />
                <input aria-label="Search experiment records" value={searchInput} onChange={event => setSearchInput(event.target.value)} placeholder="Search ID, name, campaign, sample or YAML metadata" />
              </label>
              <button type="button" className="workspace-data-refresh" disabled={loading} onClick={() => void loadData()}>
                <RefreshCw size={13} className={loading ? 'spinning' : ''} /> Refresh
              </button>
            </div>
            {dataError && <div className="workspace-data-error"><AlertCircle size={14} />{dataError}</div>}
            <div className="workspace-table-wrap">
              <table className="workspace-table workspace-experiment-table">
                <thead><tr><th>Experiment</th><th>Campaign / run</th><th>Sample</th><th>Elements / stoichiometry</th><th>Status</th><th>Data folder</th></tr></thead>
                <tbody>
                  {(records?.items || []).map(experiment => (
                    <tr key={experiment.id}>
                      <td><b>{experiment.name}</b><small><code>{experiment.experiment_id}</code></small>{experiment.source_experiment_id && <small>Source: {experiment.source_experiment_id}</small>}</td>
                      <td>{experiment.campaign_name || 'Standalone'}<small>{experiment.campaign_id ? `${experiment.campaign_id} · Run ${experiment.run_number || 1}` : 'No campaign'}</small></td>
                      <td>{experiment.sample_name || '—'}<small>{experiment.sample_id || ''}</small></td>
                      <td>{experiment.elements.length ? experiment.elements.join(', ') : '—'}<small>{Object.entries(experiment.stoichiometry || {}).map(([element, amount]) => `${element}: ${amount}`).join(' · ')}</small></td>
                      <td><DataStatus value={experiment.status} /></td>
                      <td><code className="workspace-data-path">{experiment.data_path || '—'}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {loading && <div className="workspace-data-empty">Reading local database…</div>}
              {!loading && !dataError && !(records?.items.length) && <div className="workspace-data-empty">No experiment records match this search.</div>}
            </div>
            <div className="workspace-data-pagination">
              <span>{records ? `Showing ${records.total ? records.offset + 1 : 0}–${Math.min(records.offset + records.limit, records.total)} of ${records.total} records` : '—'}</span>
              <div>
                <button type="button" disabled={!records || records.offset === 0 || loading} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</button>
                <span>Page {currentPage} of {pages}</span>
                <button type="button" disabled={!records || records.offset + records.limit >= records.total || loading} onClick={() => setOffset(offset + 25)}>Next</button>
              </div>
            </div>
          </SettingsCard>
          <p className="workspace-footnote">This view reads existing SQLite records only. It does not create, edit, delete, upload, or move any data.</p>
        </>
      )}

      {tab === 'nomad' && (
        <>
          <section className="workspace-card workspace-nomad-health">
            <div className="workspace-nomad-health-heading">
              <div className="workspace-card-heading">
                <span className="workspace-card-icon"><Server size={17} /></span>
                <h3>NOMAD API health</h3>
              </div>
              <button type="button" className="workspace-data-refresh" disabled={nomadLoading} onClick={() => void checkNomad()}>
                <RefreshCw size={13} className={nomadLoading ? 'spinning' : ''} /> Check now
              </button>
            </div>
            {nomadError && <div className="workspace-data-error"><AlertCircle size={14} />{nomadError}</div>}
            {nomadLoading && !nomad && <div className="workspace-data-empty">Checking NOMAD API…</div>}
            {nomad && (
              <>
                <div className="workspace-nomad-health-status">
                  {nomad.status === 'online' ? <CheckCircle2 size={21} /> : nomad.status === 'authentication_required' || nomad.status === 'rate_limited' ? <Clock3 size={21} /> : <AlertCircle size={21} />}
                  <div><DataStatus value={nomad.status} /><p>{nomad.message}</p></div>
                </div>
                <div className="workspace-setting-list workspace-nomad-details">
                  <div className="workspace-setting"><span>API base URL</span><strong className="mono">{nomad.api_url || 'Not configured'}</strong></div>
                  <div className="workspace-setting"><span>Health request</span><strong className="mono">{nomad.check_url || '—'}</strong></div>
                  <div className="workspace-setting"><span>HTTP status</span><strong>{nomad.http_status ?? '—'}</strong></div>
                  <div className="workspace-setting"><span>Response time</span><strong>{nomad.latency_ms === null ? '—' : `${nomad.latency_ms} ms`}</strong></div>
                  <div className="workspace-setting"><span>Last checked</span><strong>{formatDate(nomad.checked_at)}</strong></div>
                </div>
              </>
            )}
          </section>
          <p className="workspace-footnote">The health check sends a single read-only request to NOMAD's Entries API. A successful check confirms API reachability; it does not test upload permissions or create or modify NOMAD records. Configure the deployment-specific API base URL under the <code>nomad</code> section of <code>backend/config/orchestration_config.yaml</code>.</p>
        </>
      )}
    </div>
  )
}
