import { Activity, Database, FolderOpen, Gauge, LockKeyhole, Server, Settings2, UploadCloud } from 'lucide-react'
import type { ReactNode } from 'react'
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

export function NomadUploadsPage() {
  return (
    <div className="workspace-page">
      <div className="workspace-page-heading">
        <div>
          <span className="workspace-eyebrow">DATA AND FILES</span>
          <h2>NOMAD upload monitoring</h2>
          <p>A status overview for experimental data packages sent to NOMAD.</p>
        </div>
      </div>

      <section className="workspace-card workspace-nomad-card">
        <div className="workspace-nomad-icon"><UploadCloud size={25} /></div>
        <div>
          <span className="workspace-coming-soon">Planned</span>
          <h3>NOMAD upload dashboard</h3>
          <p>This section will show the upload status of experimental data packages, including pending, successful, and failed uploads.</p>
        </div>
      </section>

      <SettingsCard icon={<Database size={17} />} title="Information shown here">
        <div className="workspace-nomad-status-list">
          <div><span className="workspace-status-dot pending" /><b>Pending</b><span>Waiting to be uploaded</span></div>
          <div><span className="workspace-status-dot uploaded" /><b>Uploaded</b><span>Successfully stored in NOMAD</span></div>
          <div><span className="workspace-status-dot failed" /><b>Failed</b><span>Upload needs attention</span></div>
        </div>
      </SettingsCard>
    </div>
  )
}
