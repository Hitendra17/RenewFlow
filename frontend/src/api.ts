const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1').replace(/\/$/, '')

export type Customer = { customer_id: string; first_name: string; last_name: string; email: string; phone: string | null; communication_preferences: string[] }
export type Policy = { policy_id: string; policy_number: string; customer_id: string; policy_type: string; coverage_amount: number; premium_amount: number; start_date: string; expiry_date: string; policy_status: string; auto_renew_enabled: boolean }
export type Renewal = { renewal_id: string; policy_id: string; renewal_cycle: number; renewal_status: string; proposed_premium: number; renewal_start_date: string; response_deadline: string; workflow_id: string | null }
export type Task = { task_id: string; renewal_id: string; policy_id: string; policy_number: string; task_type: string; task_status: string; due_date: string; resolution: string | null }
export type Payment = { payment_id: string; renewal_id: string; amount: number; payment_status: string; verification_attempts: number; verified_at: string | null; gateway_reference: string | null; created_at: string }
export type Workflow = { renewal_id: string; policy_id: string; policy_number: string; renewal_cycle: number; renewal_status: string; workflow_id: string | null; response_deadline: string; updated_at: string }
export type Notice = { notice_id: string; renewal_id: string; notification_type: string; channel: string; delivery_status: string; attempt_count: number; last_error: string | null; sent_at: string | null }
export type Metrics = { total_renewals: number; renewed: number; pending: number; open_agent_tasks: number; payment_issues: number; conversion_rate: number }
export type AnalyticsPortfolio = {
  as_of: string; policy_count: number; renewal_count: number; renewal_status_counts: Record<string, number>;
  renewal_conversion_rate: number; premium_change_average_percent: number; premium_change_sample_size: number;
  latest_policy_risk_distribution: Record<string, number>; recommendations_pending_review: number;
  workflow_performance: { completed_renewals: number; median_days_to_terminal_status: number | null };
  open_agent_tasks_by_type: Record<string, number>; interpretation: string
}
export type Recommendation = {
  recommendation_id: string; policy_id: string; renewal_id: string; model_version: string; risk_score: number;
  risk_band: 'LOW' | 'MEDIUM' | 'HIGH'; churn_likelihood: number; likelihood_label: string;
  premium_change_percent: number; current_premium: number; proposed_premium: number; suggested_premium: number;
  recommendation_type: string; feature_snapshot: Record<string, string | number>; explanation: {
    method: string; risk_band: string; factors: { factor: string; points: number; detail: string; observed: unknown }[];
    suggestion_note: string; decision_boundary: string; excluded_inputs: string[]
  }; review_status: string; reviewer_id: string | null; reviewer_note: string | null; created_at: string
}
export type AgentPriority = {
  task_id: string; renewal_id: string; policy_id: string; policy_number: string; task_type: string;
  task_status: string; assigned_agent_id: string | null; due_date: string; priority_score: number;
  priority_reasons: string[]; automatically_assigned: false
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { ...(init?.body ? { 'Content-Type': 'application/json' } : {}), ...init?.headers },
  })
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    try { const body = await response.json(); message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body) } catch { /* use status */ }
    throw new Error(message)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  customers: () => request<Customer[]>('/customers?limit=200'),
  createCustomer: (body: Partial<Customer>) => request<Customer>('/customers', { method: 'POST', body: JSON.stringify(body) }),
  policies: () => request<Policy[]>('/policies?limit=200'),
  createPolicy: (body: Record<string, unknown>) => request<Policy>('/policies', { method: 'POST', body: JSON.stringify(body) }),
  renewals: () => request<Renewal[]>('/renewals'),
  dashboard: () => request<Record<string, number>>('/admin/dashboard'),
  metrics: () => request<Metrics>('/admin/renewal-metrics'),
  workflows: () => request<Workflow[]>('/admin/workflows'),
  tasks: () => request<Task[]>('/agents/tasks'),
  payments: () => request<Payment[]>('/payments'),
  notices: (id: string) => request<Notice[]>(`/renewals/${id}/notices`),
  workflow: (id: string) => request<{ status: string; progress: string[]; workflow_id?: string }>(`/renewals/${id}/workflow`),
  start: (id: string) => request<{ workflow_id: string; status: string }>(`/renewals/${id}/start`, { method: 'POST' }),
  decision: (id: string, type: string) => request(`/renewals/${id}/decision`, { method: 'POST', body: JSON.stringify({ type }) }),
  payment: (id: string) => request<{ payment_id: string | null; status: string }>(`/payments`, { method: 'POST', body: JSON.stringify({ renewal_id: id }) }),
  resolveTask: (id: string, type: string, details: string) => request(`/agents/tasks/${id}/resolve`, { method: 'POST', body: JSON.stringify({ type, details }) }),
  escalateTask: (id: string) => request(`/agents/tasks/${id}/escalate`, { method: 'POST' }),
  analyticsPortfolio: () => request<AnalyticsPortfolio>('/admin/analytics/portfolio'),
  recommendations: (status = 'PENDING_REVIEW') => request<Recommendation[]>(`/admin/analytics/recommendations?review_status=${status}`),
  scoreRecommendation: (policy_id: string, renewal_id?: string) => request<Recommendation>('/admin/analytics/recommendations/score', { method: 'POST', body: JSON.stringify({ policy_id, renewal_id }) }),
  reviewRecommendation: (id: string, decision: 'APPROVE' | 'REJECT' | 'MODIFY', modified_premium?: number, note?: string) => request<Recommendation>(`/admin/analytics/recommendations/${id}/review`, { method: 'POST', body: JSON.stringify({ decision, modified_premium, note }) }),
  agentPriorities: () => request<AgentPriority[]>('/admin/analytics/agent-priorities'),
}
