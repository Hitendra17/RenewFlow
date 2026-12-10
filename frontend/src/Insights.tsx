import { useEffect, useState } from 'react'
import type React from 'react'
import { Activity, ArrowRight, Check, Clock3, RefreshCw, ShieldCheck, Sparkles, Users } from 'lucide-react'
import { api, type AgentPriority, type AnalyticsPortfolio, type Policy, type Recommendation } from './api'

const money = (value: number) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(Number(value || 0))
const pct = (value: number) => `${Number(value || 0).toFixed(1)}%`

export default function Insights({ policies }: { policies: Policy[] }) {
  const [portfolio, setPortfolio] = useState<AnalyticsPortfolio | null>(null)
  const [recommendations, setRecommendations] = useState<Recommendation[]>([])
  const [priorities, setPriorities] = useState<AgentPriority[]>([])
  const [selectedPolicy, setSelectedPolicy] = useState('')
  const [modified, setModified] = useState<Record<string, string>>({})
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function load() {
    setLoading(true); setError('')
    try {
      const [p, r, q] = await Promise.all([api.analyticsPortfolio(), api.recommendations(), api.agentPriorities()])
      setPortfolio(p); setRecommendations(r); setPriorities(q)
      if (!selectedPolicy && policies[0]) setSelectedPolicy(policies[0].policy_id)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load analytics.') }
    finally { setLoading(false) }
  }
  useEffect(() => { void load() }, [])

  async function score() {
    if (!selectedPolicy) return
    setBusy(true); setError(''); setMessage('')
    try {
      const rec = await api.scoreRecommendation(selectedPolicy)
      setMessage(`Recommendation ready for ${policies.find(p => p.policy_id === selectedPolicy)?.policy_number || 'policy'}. It is advisory and awaits a human review.`)
      if (rec.review_status === 'PENDING_REVIEW') setRecommendations(current => [rec, ...current.filter(item => item.recommendation_id !== rec.recommendation_id)])
      await load()
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not create recommendation.') }
    finally { setBusy(false) }
  }
  async function review(item: Recommendation, decision: 'APPROVE' | 'REJECT' | 'MODIFY') {
    const value = Number(modified[item.recommendation_id] || item.suggested_premium)
    if (decision === 'MODIFY' && (!Number.isFinite(value) || value <= 0)) { setError('Enter a positive modified premium.'); return }
    setBusy(true); setError(''); setMessage('')
    try {
      await api.reviewRecommendation(item.recommendation_id, decision, decision === 'MODIFY' ? value : undefined, notes[item.recommendation_id])
      setMessage(decision === 'REJECT' ? 'Recommendation rejected and recorded.' : 'Human-reviewed offer saved to the renewal record.')
      await load()
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not save review.') }
    finally { setBusy(false) }
  }

  const risk = portfolio?.latest_policy_risk_distribution || { LOW: 0, MEDIUM: 0, HIGH: 0 }
  const totalRisk = Object.values(risk).reduce((sum, value) => sum + value, 0)
  return <div className="insights-page">
    <div className="page-heading"><div><div className="eyebrow">RETENTION INTELLIGENCE</div><h1>Portfolio insights</h1><p>Explainable renewal signals, reviewable offer suggestions, and service priorities.</p></div><button className="secondary" onClick={() => void load()} disabled={loading}><RefreshCw size={15} /> Refresh</button></div>
    {error && <div className="error-banner" role="alert">{error}</div>}{message && <div className="success-banner" role="status"><Check size={15} />{message}</div>}
    {loading && <div className="loading-line"><span /> Loading portfolio insights…</div>}
    <div className="insight-disclaimer"><ShieldCheck size={17} /><div><b>Decision support only</b><span>The rules are transparent but not trained or statistically calibrated. They never determine eligibility, pricing, or renewal outcomes. A qualified reviewer must approve every proposed offer.</span></div></div>
    <div className="metric-grid">
      <InsightMetric title="Policy book" value={String(portfolio?.policy_count ?? 0)} foot={`${portfolio?.renewal_count ?? 0} recorded renewal cycles`} icon={<ShieldCheck />} />
      <InsightMetric title="Closed renewal conversion" value={pct((portfolio?.renewal_conversion_rate ?? 0) * 100)} foot="Renewed among closed renewal outcomes" icon={<Activity />} />
      <InsightMetric title="Average premium change" value={pct(portfolio?.premium_change_average_percent ?? 0)} foot={`${portfolio?.premium_change_sample_size ?? 0} scored policy renewals`} icon={<Sparkles />} />
      <InsightMetric title="Median resolution time" value={portfolio?.workflow_performance.median_days_to_terminal_status == null ? '—' : `${portfolio.workflow_performance.median_days_to_terminal_status} days`} foot={`${portfolio?.workflow_performance.completed_renewals ?? 0} closed renewals`} icon={<Clock3 />} />
    </div>
    <div className="insight-columns">
      <section className="panel insight-panel"><div className="panel-title"><div><h2>Latest policy risk mix</h2><p>One latest stored signal per policy</p></div></div><div className="risk-mix">{(['HIGH', 'MEDIUM', 'LOW'] as const).map(band => <div className="risk-line" key={band}><div><span className={`risk-dot ${band.toLowerCase()}`} /><b>{band}</b><strong>{risk[band] || 0}</strong></div><div className="risk-track"><i className={`risk-fill ${band.toLowerCase()}`} style={{ width: `${totalRisk ? ((risk[band] || 0) / totalRisk) * 100 : 0}%` }} /></div></div>)}</div><div className="status-summary"><b>Renewal outcomes</b>{Object.entries(portfolio?.renewal_status_counts || {}).map(([status, count]) => <span key={status}>{status.replaceAll('_', ' ').toLowerCase()} <strong>{count}</strong></span>)}</div></section>
      <section className="panel insight-panel"><div className="panel-title"><div><h2>Agent work priorities</h2><p>Sorted by due date, escalation, and task type. No automatic assignment.</p></div><Users size={17} /></div>{priorities.length ? <div className="priority-list">{priorities.slice(0, 8).map(task => <article className="priority-row" key={task.task_id}><div className="priority-score">{task.priority_score}</div><div><b>{task.policy_number} · {task.task_type.replaceAll('_', ' ').toLowerCase()}</b><small>{task.priority_reasons.join(' · ')}</small></div><span>{new Date(`${task.due_date}T00:00:00`).toLocaleDateString()}</span></article>)}</div> : <p className="insight-empty">No open agent tasks need prioritization.</p>}</section>
    </div>
    <section className="panel generate-panel"><div><div className="eyebrow">EXPLAINABLE HEURISTIC · RULES-V1</div><h2>Score a policy renewal</h2><p>Uses premium change, notice delivery, prior renewal outcomes, payment issues, open service tasks, and response deadline.</p></div><div className="generate-controls"><select className="select" value={selectedPolicy} onChange={e => setSelectedPolicy(e.target.value)}><option value="">Choose a policy</option>{policies.map(policy => <option key={policy.policy_id} value={policy.policy_id}>{policy.policy_number} · {policy.policy_type}</option>)}</select><button className="primary" disabled={busy || !selectedPolicy} onClick={() => void score()}><Sparkles size={15} /> {busy ? 'Working…' : 'Generate review'}</button></div></section>
    <section className="panel recommendations-panel"><div className="panel-title"><div><h2>Recommendations awaiting review</h2><p>{portfolio?.recommendations_pending_review ?? 0} pending · approve, modify, or reject with an audit record</p></div><span className="count-pill">{recommendations.length}</span></div>
      {recommendations.length ? <div className="recommendation-list">{recommendations.map(item => { const policy = policies.find(p => p.policy_id === item.policy_id); return <article className="recommendation-card" key={item.recommendation_id}><div className="recommendation-head"><div><div className="eyebrow">{policy?.policy_number || item.policy_id.slice(0, 8)} · {item.recommendation_type.replaceAll('_', ' ').toLowerCase()}</div><h3><span className={`risk-dot ${item.risk_band.toLowerCase()}`} /> {item.risk_band} signal <small>Score {item.risk_score}/100</small></h3><p>{item.likelihood_label}</p></div><div className="premium-compare"><small>Current → proposed</small><b>{money(item.current_premium)} <ArrowRight size={14} /> {money(item.proposed_premium)}</b><small>Suggested for review: {money(item.suggested_premium)}</small></div></div>
        <div className="factor-list">{item.explanation.factors.map(factor => <div className="factor-row" key={factor.factor}><span>+{factor.points}</span><div><b>{factor.factor.replaceAll('_', ' ')}</b><small>{factor.detail}</small></div><em>{typeof factor.observed === 'object' ? JSON.stringify(factor.observed) : String(factor.observed)}</em></div>)}</div><p className="recommendation-note">{item.explanation.suggestion_note}</p><div className="review-controls"><input aria-label="Reviewer note" placeholder="Reviewer note (optional)" value={notes[item.recommendation_id] || ''} onChange={e => setNotes(current => ({ ...current, [item.recommendation_id]: e.target.value }))} /><input aria-label="Modified premium" type="number" min="0.01" step="0.01" value={modified[item.recommendation_id] ?? item.suggested_premium.toFixed(2)} onChange={e => setModified(current => ({ ...current, [item.recommendation_id]: e.target.value }))} /><button disabled={busy} className="primary small" onClick={() => void review(item, 'APPROVE')}>Approve suggested</button><button disabled={busy} className="secondary small" onClick={() => void review(item, 'MODIFY')}>Modify & approve</button><button disabled={busy} className="danger-button small" onClick={() => void review(item, 'REJECT')}>Reject</button></div></article> })}</div> : <div className="insight-empty">No pending recommendations. Generate one for a policy with an active renewal.</div>}
    </section>
  </div>
}

function InsightMetric({ title, value, foot, icon }: { title: string; value: string; foot: string; icon: React.ReactNode }) {
  return <article className="metric-card"><div className="metric-icon violet">{icon}</div><small>{title}</small><strong>{value}</strong><div className="metric-change">{foot}</div></article>
}
