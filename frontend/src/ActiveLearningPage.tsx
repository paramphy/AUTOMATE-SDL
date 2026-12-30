import { useCallback, useEffect, useState } from 'react'
import { Activity, AlertCircle, ArrowUpRight, Download, Pause, Play, RefreshCw, Square } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api } from './api'
import type { ActiveLearningStatus } from './types'
import './active-learning.css'

const outcomeLabels: Record<string, string> = {
  bandgap_eV: 'Bandgap',
  log10_sheet_resistance: 'Log sheet resistance',
  optical_absorption_800nm_pct: 'Optical absorption',
  spectral_homogeneity_score: 'Spectral homogeneity',
}

function formatNumber(value?: number | null, digits = 3) {
  return value === null || value === undefined || !Number.isFinite(value)
    ? '—'
    : value.toFixed(digits)
}

function stateClass(value?: string) {
  return String(value || 'unknown').toLowerCase().replace(/[^a-z0-9_-]/g, '-')
}

function StatusPill({ value }: { value?: string }) {
  return <span className={'al-status ' + stateClass(value)}>{String(value || 'Not started').replace(/_/g, ' ')}</span>
}

function MetricCard({
  name,
  observations,
  uncertainty,
  reduction,
}: {
  name: string
  observations?: number
  uncertainty?: number
  reduction?: number
}) {
  const bar = uncertainty === undefined ? 0 : Math.max(2, Math.min(100, uncertainty * 100))
  return (
    <div className="al-metric-card">
      <div className="al-metric-heading">
        <b>{name}</b>
        <small>{observations ?? 0} observations</small>
      </div>
      <div className="al-metric-value">
        <strong>{formatNumber(uncertainty, 3)}</strong>
        <span>mean posterior SD</span>
      </div>
      <div className="al-meter"><span style={{ width: String(bar) + '%' }} /></div>
      <small className="al-muted">
        {reduction === undefined ? 'Baseline not established' : (reduction * 100).toFixed(1) + '% change from baseline'}
      </small>
    </div>
  )
}

export function ActiveLearningPage() {
  const [status, setStatus] = useState<ActiveLearningStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const refresh = useCallback(async () => {
    try {
      const next = await api.activeLearningStatus()
      setStatus(next)
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not read active-learning status.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => void refresh(), 5000)
    return () => window.clearInterval(timer)
  }, [refresh])

  async function sendAction(action: 'start' | 'pause' | 'resume' | 'stop') {
    if (action === 'stop' && !window.confirm('Stop active learning? Current recommendations and measurements will be preserved.')) return
    setBusy(action)
    setError('')
    setNotice('')
    try {
      const result = await api.activeLearningAction(action)
      setNotice(result.message)
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not ' + action + ' active learning.')
    } finally {
      setBusy('')
    }
  }

  const candidate = status?.candidate_file
  const counts = status?.counts
  const model = status?.model
  const outcomes = model?.outcomes || {}
  const recommendations = status?.recent_recommendations || []
  const isRunning = Boolean(status?.engine_running)
  const state = status?.state || 'NOT_STARTED'
  const needsSetup = Boolean(status && !status.engine_ready)

  return (
    <div className="al-page">
      <div className="al-heading">
        <div>
          <span className="al-eyebrow">EXPERIMENTAL DISCOVERY</span>
          <h2>Active learning</h2>
          <p>Use measured results to guide the next experiments across the candidate pool.</p>
        </div>
        <div className="al-heading-actions">
          <StatusPill value={state} />
          <button className="action" disabled={loading} onClick={() => void refresh()}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {error && <div className="al-message error"><AlertCircle size={16} /><span>{error}</span></div>}
      {notice && <div className="al-message notice"><Activity size={16} /><span>{notice}</span></div>}

      <div className="al-links">
        <Link to="/">Dashboard <ArrowUpRight size={13} /></Link>
        <Link to="/campaigns">Campaign Manager <ArrowUpRight size={13} /></Link>
        <a href="/api/v1/active-learning/recommendations.csv" download>
          <Download size={13} /> Download recommendations
        </a>
      </div>

      {needsSetup && (
        <section className="al-card al-setup-card">
          <b>Active-learning environment is not installed</b>
          <p>Run this once from PowerShell to create the separate Python 3.12 environment. The main AUTOMATE-SDL backend environment remains unchanged.</p>
          <code>.\backend\setup-active-learning.ps1</code>
        </section>
      )}

      {!candidate?.exists && (
        <section className="al-card al-setup-card">
          <b>Candidate CSV not found</b>
          <p>Copy your Sobol-generated file to the path below. It must contain a unique candidate_id, the configured input columns and the four outcome columns. Leave outcome cells empty until results are measured.</p>
          <code>{status?.files?.candidate_pool || 'backend/data/active_learning/candidate_pool.csv'}</code>
        </section>
      )}
      {candidate?.exists && !candidate.valid && (
        <section className="al-card al-error-card">
          <b>Candidate CSV needs attention</b>
          <p>{candidate.error || 'The candidate file does not match the configured schema.'}</p>
        </section>
      )}

      <div className="al-stat-grid">
        <div className="al-stat"><small>Candidate pool</small><strong>{candidate?.rows?.toLocaleString() ?? '—'}</strong><span>Available conditions</span></div>
        <div className="al-stat"><small>Completed</small><strong>{candidate?.completed?.toLocaleString() ?? counts?.completed ?? 0}</strong><span>Measured experiments</span></div>
        <div className="al-stat"><small>Awaiting results</small><strong>{counts?.awaiting_results ?? 0}</strong><span>Current recommendation batch</span></div>
        <div className="al-stat"><small>Remaining</small><strong>{counts?.remaining?.toLocaleString() ?? '—'}</strong><span>Available, not yet recommended</span></div>
      </div>

      <section className="al-card">
        <div className="al-card-heading">
          <div><h3>Learning status</h3><p>{status?.message || 'Start the worker when the candidate CSV and Python environment are ready.'}</p></div>
          <StatusPill value={status?.phase || state} />
        </div>
        <div className="al-details-grid">
          <div><small>Method</small><b>{model?.acquisition_function || 'qNegIntegratedPosteriorVariance'}</b></div>
          <div><small>Model</small><b>{model?.type || 'Four independent Gaussian Processes'}</b></div>
          <div><small>Iteration</small><b>{status?.iteration ?? 0}</b></div>
          <div><small>Convergence</small><b>{status?.convergence?.status || 'Not assessed'}</b></div>
        </div>
        {status?.convergence?.interpretation && <p className="al-muted al-convergence-note">{status.convergence.interpretation}</p>}
        {status?.last_error && <div className="al-inline-error"><AlertCircle size={14} />{status.last_error}</div>}
        <div className="al-controls">
          <button className="action primary" disabled={!!busy || !candidate?.valid || !status?.engine_ready || isRunning} onClick={() => void sendAction('start')}>
            <Play size={13} />{busy === 'start' ? 'Starting…' : 'Start'}
          </button>
          <button className="action" disabled={!!busy || !isRunning || state === 'PAUSED'} onClick={() => void sendAction('pause')}>
            <Pause size={13} />{busy === 'pause' ? 'Pausing…' : 'Pause'}
          </button>
          <button className="action primary" disabled={!!busy || !isRunning || state !== 'PAUSED'} onClick={() => void sendAction('resume')}>
            <Play size={13} />{busy === 'resume' ? 'Resuming…' : 'Resume'}
          </button>
          <button className="action danger" disabled={!!busy || !isRunning} onClick={() => void sendAction('stop')}>
            <Square size={12} />{busy === 'stop' ? 'Stopping…' : 'Stop'}
          </button>
          <span className="al-muted">The worker never dispatches experiments to stations.</span>
        </div>
      </section>

      <section className="al-card">
        <div className="al-card-heading">
          <div><h3>Model uncertainty</h3><p>Mean posterior standard deviation, standardized separately for each outcome.</p></div>
          {status?.convergence?.global_uncertainty_reduction_fraction !== undefined && (
            <span className="al-global-reduction">{(status.convergence.global_uncertainty_reduction_fraction * 100).toFixed(1)}% vs. baseline</span>
          )}
        </div>
        <div className="al-metric-grid">
          {Object.entries(outcomeLabels).map(([key, label]) => (
            <MetricCard
              key={key}
              name={label}
              observations={outcomes[key]?.observations ?? model?.observations?.[key]}
              uncertainty={outcomes[key]?.mean_posterior_sd_standardized}
              reduction={outcomes[key]?.uncertainty_reduction_fraction}
            />
          ))}
        </div>
        <p className="al-footnote">A negative change can occur after model refitting. It means the new model estimates greater uncertainty than its initial baseline; it is not a system error.</p>
      </section>

      <section className="al-card">
        <div className="al-card-heading">
          <div><h3>Latest recommended experiments</h3><p>Recommendations are written to CSV for review and manual transfer into Campaign Manager.</p></div>
        </div>
        <div className="al-table-wrap">
          <table className="al-table">
            <thead><tr><th>Candidate</th><th>Iteration</th><th>Batch order</th><th>Cu fraction</th><th>Sulfurization (°C)</th><th>Acquisition score</th><th>Status</th></tr></thead>
            <tbody>
              {recommendations.map((item) => (
                <tr key={String(item.iteration) + '-' + item.candidate_id}>
                  <td><b>{item.candidate_id}</b></td>
                  <td>{item.iteration ?? '—'}</td>
                  <td>{item.batch_order ?? '—'}</td>
                  <td>{formatNumber(item.parameters?.cu_fraction, 4)}</td>
                  <td>{formatNumber(item.parameters?.sulfurization_temp_C, 1)}</td>
                  <td>{formatNumber(item.combined_acquisition_score, 5)}</td>
                  <td><StatusPill value={item.recommendation_status} /></td>
                </tr>
              ))}
              {!recommendations.length && <tr><td colSpan={7} className="al-empty">No recommendations yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <div className="al-footnote al-path-note">
        Runtime files: <code>{status?.directory || 'backend/data/active_learning'}</code>
        {status?.last_updated && <span> · Updated {new Date(status.last_updated).toLocaleString()}</span>}
      </div>
    </div>
  )
}
