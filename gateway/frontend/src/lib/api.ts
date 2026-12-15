/**
 * api.ts - Client HTTP centralise pour toute l'application frontend.
 *
 * Utilise Axios avec :
 *   - Base URL configurable via VITE_API_URL (défaut : /api/v1 sur la même origine)
 *   - Intercepteur request : ajoute automatiquement le JWT Bearer token
 *   - Intercepteur response : redirige vers /login sur 401 (token expire)
 *
 * Fonctions exportees par section :
 *   - Auth        : login
 *   - Provisioning : getOperations, getOperation, createProvision, updateProvision, deleteProvision
 *   - Regles      : getRules, createRule, updateRule, getRuleVersions, restoreRule, testExpression, previewRules
 *   - Demandes    : createAccessRequest, listAccessRequests, getPendingApprovals, approveWorkflow, rejectWorkflow
 *   - Reconcile   : startReconciliation, getReconciliationJobs, getDiscrepancies, resolveDiscrepancies
 *   - Live        : getLiveStats, compareSystems, searchUser, syncUser
 *   - AI          : queryAI, getAIConfig, updateAIConfig
 *   - Admin       : getSystemStatus, emergencyStop, resumeProvisioning, getConnectorsStatus
 *   - Connectors  : getConnectors, createConnector, testConnector, runHealthChecks
 *   - MidPoint    : getMidpointUsers, createMidpointUser, assignRole, removeRole
 *   - Users       : getGatewayUsers, createGatewayUser, updateUserRoles, deleteGatewayUser
 *   - LDAP Groups : getLdapGroups, getGroupDetails, addMemberToGroup, removeMemberFromGroup
 *   - Scheduler   : getScheduledJobs, createDailySync, createIntervalSync, deleteJob
 */
import axios from 'axios'
import { useAuthStore } from '../store/auth'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '/api/v1',
  headers: {
    'Content-Type': 'application/json',
  },
})

// Add auth token to requests
api.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// Session expiree ou revoquee : retour a la connexion.
// Mot de passe initial a changer : redirection vers l'ecran dedie.
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const url: string = error.config?.url || ''
    if (error.response?.status === 401 && !url.includes('/admin/token')) {
      useAuthStore.getState().logout()
      window.location.href = '/login'
    } else if (
      error.response?.status === 403 &&
      error.response?.data?.detail === 'password_change_required' &&
      window.location.pathname !== '/change-password'
    ) {
      window.location.href = '/change-password'
    }
    return Promise.reject(error)
  }
)

// Auth
export const login = async (username: string, password: string) => {
  const formData = new URLSearchParams()
  formData.append('username', username)
  formData.append('password', password)

  const response = await api.post('/admin/token', formData, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  })
  return response.data as {
    access_token: string
    token_type: string
    expires_in: number
    must_change_password: boolean
  }
}

export const getMe = async () => {
  const response = await api.get('/admin/me')
  return response.data as {
    username: string
    roles: string[]
    permissions: string[]
    must_change_password: boolean
  }
}

export const changePassword = async (current_password: string, new_password: string) => {
  const response = await api.post('/admin/password', { current_password, new_password })
  return response.data
}

export const logoutSession = async () => {
  const response = await api.post('/admin/logout')
  return response.data
}

// Regles d'attributs (RGL-01 a RGL-03)
export type RuleTarget = 'identity' | 'ldap' | 'odoo' | 'keycloak' | 'intranet'

export interface AttributeRule {
  id: string
  target_system: RuleTarget
  target_attribute: string
  expression: string
  priority: number
  is_active: boolean
  description: string | null
  version: number
  updated_by: string
  updated_at: string | null
}

export interface RuleVersion {
  version: number
  expression: string
  priority: number
  is_active: boolean
  description: string | null
  changed_by: string
  changed_at: string
}

export const getRules = async (target_system?: RuleTarget): Promise<AttributeRule[]> => {
  const response = await api.get('/rules/', { params: target_system ? { target_system } : {} })
  return response.data
}

export const createRule = async (data: Partial<AttributeRule>): Promise<AttributeRule> => {
  const response = await api.post('/rules/', data)
  return response.data
}

export const updateRule = async (id: string, data: Partial<AttributeRule>): Promise<AttributeRule> => {
  const response = await api.put(`/rules/${id}`, data)
  return response.data
}

export const getRuleVersions = async (id: string): Promise<RuleVersion[]> => {
  const response = await api.get(`/rules/${id}/versions`)
  return response.data
}

export const restoreRule = async (id: string, version: number): Promise<AttributeRule> => {
  const response = await api.post(`/rules/${id}/restore/${version}`)
  return response.data
}

export const testExpression = async (expression: string, data: Record<string, string>) => {
  const response = await api.post('/rules/test', { expression, data })
  return response.data as { success: boolean; value: string | null; error: string | null }
}

export const previewRules = async (data: Record<string, string>) => {
  const response = await api.post('/rules/test', { data })
  return response.data as { attributes: Record<string, Record<string, string>>; errors: { target_system: string; attribute: string; error: string }[] }
}

// Demandes d'acces et approbations (circuit unique, dans la console)
export type RequestType = 'joiner' | 'mover' | 'leaver' | 'access'

export interface WorkflowLevel {
  level: number
  role: string
  name: string
  timeout_hours: number
}

export interface WorkflowInstance {
  id: string
  operation_id: string
  request_type: RequestType
  requested_by: string
  status: 'pending' | 'approved' | 'rejected' | 'cancelled' | 'expired'
  current_level: number
  total_levels: number
  current_level_name: string | null
  current_level_role: string | null
  levels: WorkflowLevel[]
  request_data: Record<string, any>
  started_at: string | null
  completed_at: string | null
  expires_at: string | null
  closed_by: string | null
  risk?: { score: number; level: RiskLevel; degraded: boolean } | null
}

export type RiskLevel = 'low' | 'medium' | 'high' | 'critical'

export interface RiskAssessment {
  id: string
  score: number
  level: RiskLevel
  justification: string
  recommendation: 'approve' | 'review' | 'reject'
  attention_points: string[]
  rule_factors: { code: string; points: number; label: string }[]
  rule_score: number | null
  sod_conflicts: { rule: string; severity: string; [key: string]: any }[]
  facts: { id: string; text: string; cited: boolean }[]
  llm_provider: string | null
  llm_model: string | null
  degraded: boolean
  created_at: string | null
}

export interface WorkflowDecision {
  level: number
  approver: string
  decision: 'approved' | 'rejected'
  comments: string | null
  decided_at: string | null
}

export interface AccessRequestDetail {
  id: string
  request_type: RequestType
  status: string
  account_id: string
  input_attributes: Record<string, any>
  requested_by: string
  error_message: string | null
  execution_result?: unknown
  created_at: string | null
  workflow: WorkflowInstance | null
  decisions: WorkflowDecision[]
}

export interface AccessRequestSummary {
  id: string
  request_type: RequestType
  status: string
  account_id: string
  display_name: string
  requested_by: string
  created_at: string | null
  workflow_id: string
  workflow_status: string
  current_level: number
  total_levels: number
}

export const createAccessRequest = async (data: Record<string, any>) => {
  const response = await api.post('/requests/', data)
  return response.data as AccessRequestDetail
}

export const listAccessRequests = async (params?: { mine?: boolean; status?: string }) => {
  const response = await api.get('/requests/', { params })
  return response.data as AccessRequestSummary[]
}

export const getAccessRequest = async (id: string) => {
  const response = await api.get(`/requests/${id}`)
  return response.data as AccessRequestDetail
}

// Analyse de risque du copilote (null tant qu'elle n'est pas prete)
export const getRequestRisk = async (id: string) => {
  const response = await api.get(`/requests/${id}/risk`)
  return response.status === 204 ? null : (response.data as RiskAssessment)
}

export const rerunRequestRisk = async (id: string) => {
  const response = await api.post(`/requests/${id}/risk`)
  return response.data as RiskAssessment
}

export const retryAccessRequest = async (id: string) => {
  const response = await api.post(`/requests/${id}/execute`)
  return response.data as AccessRequestDetail
}

// Identites (miroir MidPoint)
export interface Identity {
  id: string
  username: string
  first_name: string | null
  last_name: string | null
  email: string | null
  department: string | null
  job_title: string | null
  status: 'active' | 'disabled' | 'deleted'
  manager: string | null
  hire_date: string | null
  end_date: string | null
  last_login_at: string | null
  delete_after: string | null
}

export interface IdentityDetail extends Identity {
  entitlements: { target_system: string; entitlement: string; source: string; role: string | null }[]
  requests: { id: string; request_type: string; status: string; requested_by: string; created_at: string | null }[]
}

export const listIdentities = async (params?: { search?: string; status?: string; department?: string }) => {
  const response = await api.get('/identities/', { params })
  return response.data as Identity[]
}

export const getIdentity = async (username: string) => {
  const response = await api.get(`/identities/${encodeURIComponent(username)}`)
  return response.data as IdentityDetail
}

export const syncIdentities = async () => {
  const response = await api.post('/identities/sync')
  return response.data as { created: number; updated: number; missing_in_midpoint: number }
}

export const getWorkflowConfigs = async () => {
  const response = await api.get('/workflow/configs')
  return response.data as { request_type: RequestType; name: string; description: string; levels: WorkflowLevel[] }[]
}

export const getPendingApprovals = async () => {
  const response = await api.get('/workflow/approvals')
  return response.data as WorkflowInstance[]
}

export const approveWorkflow = async (instanceId: string, comments?: string) => {
  const response = await api.post(`/workflow/instances/${instanceId}/approve`, { comments })
  return response.data as AccessRequestDetail
}

export const rejectWorkflow = async (instanceId: string, comments: string) => {
  const response = await api.post(`/workflow/instances/${instanceId}/reject`, { comments })
  return response.data as AccessRequestDetail
}

export const cancelWorkflow = async (instanceId: string) => {
  const response = await api.post(`/workflow/instances/${instanceId}/cancel`)
  return response.data as AccessRequestDetail
}

// Reconciliation : la reference (miroir des identites) face aux systemes reels
export type Severity = 'critical' | 'high' | 'medium' | 'low'
export type ResolutionAction = 'create' | 'import' | 'disable' | 'delete' | 'revoke' | 'grant' | 'update' | 'ignore'

export interface ReconciliationJob {
  id: string
  status: 'running' | 'completed' | 'failed'
  target_systems: string[]
  source: 'live' | 'snapshot'
  started_by: string
  started_at: string
  completed_at: string | null
  stats: {
    total?: number
    by_severity?: Partial<Record<Severity, number>>
    by_type?: Record<string, number>
    by_system?: Record<string, { accounts: number; expected: number; discrepancies: number }>
  }
  errors: { system: string; error: string }[]
}

export interface Discrepancy {
  source: 'snapshot' | 'live'
  id: string
  job_id: string
  target_system: string
  account_name: string
  identity_id: string | null
  username: string | null
  discrepancy_type: string
  severity: Severity
  expected: Record<string, unknown> | null
  actual: Record<string, unknown> | null
  recommendation: ResolutionAction
  status: 'open' | 'resolved' | 'ignored' | 'failed'
  resolution: ResolutionAction | null
  resolved_by: string | null
  resolved_at: string | null
  comment: string | null
  created_at: string
  allowed_actions: ResolutionAction[]
}

export const startReconciliation = async (
  targetSystems: string[],
  snapshot?: Record<string, unknown[]>
): Promise<ReconciliationJob> => {
  const response = await api.post('/reconcile/start', { target_systems: targetSystems, snapshot })
  return response.data
}

export const getReconciliationJobs = async (): Promise<ReconciliationJob[]> => {
  const response = await api.get('/reconcile/jobs')
  return response.data
}

export const getReconciliationSummary = async (): Promise<{
  open_by_severity: Partial<Record<Severity, number>>
  open_total: number
  last_job: ReconciliationJob | null
}> => {
  const response = await api.get('/reconcile/summary')
  return response.data
}

export const getDiscrepancies = async (params: {
  job_id?: string
  status?: string
  severity?: string
  target_system?: string
}): Promise<Discrepancy[]> => {
  const response = await api.get('/reconcile/discrepancies', { params })
  return response.data
}

export const resolveDiscrepancy = async (
  id: string,
  action: ResolutionAction,
  comment?: string
): Promise<Discrepancy> => {
  const response = await api.post(`/reconcile/discrepancies/${id}/resolve`, { action, comment })
  return response.data
}

// AI Assistant
export const queryAI = async (query: string, context?: any, conversationId?: string) => {
  const response = await api.post('/ai/query', {
    query,
    context,
    conversation_id: conversationId,
  })
  return response.data
}

export const suggestMappings = async (sourceSchema: any, targetSystem: string) => {
  const response = await api.post('/ai/suggest-mappings', {
    source_schema: sourceSchema,
    target_system: targetSystem,
  })
  return response.data
}

export const getAIConfig = async () => {
  const response = await api.get('/ai/config')
  return response.data
}

export const updateAIConfig = async (data: { provider: string; api_key: string; model: string }) => {
  const response = await api.post('/ai/config', data)
  return response.data
}

// Admin
export const getSystemStatus = async () => {
  const response = await api.get('/admin/status')
  return response.data
}

export const emergencyStop = async () => {
  const response = await api.post('/admin/emergency-stop')
  return response.data
}

export const resumeProvisioning = async () => {
  const response = await api.post('/admin/resume')
  return response.data
}

export const getConnectorsStatus = async () => {
  const response = await api.get('/admin/connectors/status')
  return response.data
}

export const getMetrics = async () => {
  const response = await api.get('/admin/metrics')
  return response.data
}

// Audit (journal en ajout seul, chaine d'empreintes)
export type ActorType = 'human' | 'ai-agent' | 'system'

export interface AuditEntry {
  id: string
  seq: number
  created_at: string
  event_type: string
  action: string
  severity: string
  status: string | null
  actor: string | null
  actor_type: ActorType
  on_behalf_of: string | null
  request_id: string | null
  operation_id: string | null
  account_id: string | null
  target_system: string | null
  actor_ip: string | null
  details: Record<string, unknown> | null
}

export interface AuditSearchParams {
  query?: string
  event_types?: string[]
  actor?: string
  actor_type?: ActorType
  request_id?: string
  account_id?: string
  operation_id?: string
  limit?: number
  offset?: number
}

export interface AuditSearchResult {
  total: number
  results: AuditEntry[]
  semantic_matches: { summary: string; score: number }[] | null
}

export const searchAuditLogs = async (params: AuditSearchParams): Promise<AuditSearchResult> => {
  const response = await api.post('/admin/audit/search', params)
  return response.data
}

// Export CSV du journal filtre (AUD-04) : declenche le telechargement dans le navigateur
export const exportAuditLogs = async (params: AuditSearchParams): Promise<number> => {
  const response = await api.post('/admin/audit/export', { ...params, limit: undefined, offset: undefined }, { responseType: 'blob' })
  const disposition = String(response.headers['content-disposition'] || '')
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] || 'journal-audit.csv'
  const url = URL.createObjectURL(response.data as Blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
  return Number(response.headers['x-exported-rows'] || 0)
}

export const getRecentAuditLogs = async (
  limit?: number,
  filters: { actor_type?: ActorType; request_id?: string } = {}
): Promise<AuditEntry[]> => {
  const response = await api.get('/admin/audit/recent', { params: { limit, ...filters } })
  return response.data
}

export const verifyAuditChain = async (): Promise<{ valid: boolean; checked: number; broken_at_seq: number | null }> => {
  const response = await api.get('/admin/audit/verify')
  return response.data
}

// Live Comparison (Real-time)
export const getLiveStats = async () => {
  const response = await api.get('/live/stats')
  return response.data
}

export const compareSystems = async () => {
  const response = await api.get('/live/compare')
  return response.data
}

export const getUserCrossReference = async (identifier: string) => {
  const response = await api.get(`/live/user/${identifier}`)
  return response.data
}

export const syncUserToSystems = async (identifier: string, targetSystems: string[]) => {
  const response = await api.post(`/live/sync-user/${identifier}`, null, {
    params: { target_systems: targetSystems }
  })
  return response.data
}

export const getOdooContacts = async (limit?: number) => {
  const response = await api.get('/live/odoo/contacts', { params: { limit } })
  return response.data
}

export const checkSystemsHealth = async () => {
  const response = await api.get('/live/health-check')
  return response.data
}

// LiveSync Odoo -> MidPoint
export const getOdooEmployees = async () => {
  const response = await api.get('/live/odoo/employees')
  return response.data
}

export const compareOdooMidpoint = async () => {
  const response = await api.get('/live/sync/odoo-midpoint/compare')
  return response.data
}

export const syncOdooToMidpoint = async (employeeIds?: number[]) => {
  const params = employeeIds ? { employee_ids: employeeIds } : {}
  const response = await api.post('/live/sync/odoo-to-midpoint', null, { params })
  return response.data
}

export const syncOdooToMidpointWithApproval = async (data: {
  employee_ids?: number[]
  manager_email: string
  workflow_type?: 'full' | 'manager_only' | 'rh_it'
}) => {
  const response = await api.post('/live/sync/odoo-to-midpoint/with-approval', data)
  return response.data
}

export const executeApprovedSync = async (workflowId: string) => {
  const response = await api.post(`/live/sync/execute-approved/${workflowId}`)
  return response.data
}

// ==================== Scheduler / Planification ====================

export const getScheduledJobs = async () => {
  const response = await api.get('/scheduler/jobs')
  return response.data
}

export const getScheduledJob = async (jobId: string) => {
  const response = await api.get(`/scheduler/jobs/${jobId}`)
  return response.data
}

export const createDailySync = async (data: {
  job_id: string
  hour: number
  minute?: number
  enabled?: boolean
}) => {
  const response = await api.post('/scheduler/jobs/daily', data)
  return response.data
}

export const createIntervalSync = async (data: {
  job_id: string
  hours?: number
  minutes?: number
  enabled?: boolean
}) => {
  const response = await api.post('/scheduler/jobs/interval', data)
  return response.data
}

export const createCronSync = async (data: {
  job_id: string
  cron_expression: string
  enabled?: boolean
}) => {
  const response = await api.post('/scheduler/jobs/cron', data)
  return response.data
}

export const toggleScheduledJob = async (jobId: string, enabled: boolean) => {
  const response = await api.post(`/scheduler/jobs/${jobId}/toggle`, { enabled })
  return response.data
}

export const runJobNow = async (jobId: string) => {
  const response = await api.post(`/scheduler/jobs/${jobId}/run`)
  return response.data
}

export const deleteScheduledJob = async (jobId: string) => {
  const response = await api.delete(`/scheduler/jobs/${jobId}`)
  return response.data
}

export const getSyncHistory = async (limit?: number) => {
  const response = await api.get('/scheduler/history', { params: { limit } })
  return response.data
}

// Presets
export const createWorkdaySync = async () => {
  const response = await api.post('/scheduler/presets/workday')
  return response.data
}

export const createNightlySync = async (hour?: number) => {
  const response = await api.post('/scheduler/presets/nightly', null, { params: { hour } })
  return response.data
}

export const createHourlySync = async () => {
  const response = await api.post('/scheduler/presets/hourly')
  return response.data
}

// Connectors Management
export const getConnectors = async (params?: { connector_type?: string; is_active?: boolean }) => {
  const response = await api.get('/connectors/', { params })
  return response.data
}

export const getConnectorTypes = async () => {
  const response = await api.get('/connectors/types')
  return response.data
}

export const getConnector = async (id: string) => {
  const response = await api.get(`/connectors/${id}`)
  return response.data
}

export const createConnector = async (data: {
  name: string
  connector_type: string
  connector_subtype: string
  display_name: string
  description?: string
  configuration: Record<string, any>
  is_active?: boolean
  auto_create_in_midpoint?: boolean
}) => {
  const response = await api.post('/connectors/', data)
  return response.data
}

export const updateConnector = async (id: string, data: {
  display_name?: string
  description?: string
  configuration?: Record<string, any>
  is_active?: boolean
}) => {
  const response = await api.put(`/connectors/${id}`, data)
  return response.data
}

export const deleteConnector = async (id: string) => {
  const response = await api.delete(`/connectors/${id}`)
  return response.data
}

export const testConnector = async (id: string) => {
  const response = await api.post(`/connectors/${id}/test`)
  return response.data
}

export const testConnectorPreview = async (data: {
  connector_type: string
  connector_subtype: string
  configuration: Record<string, any>
}) => {
  const response = await api.post('/connectors/test-preview', data)
  return response.data
}

export const toggleConnector = async (id: string, isActive: boolean) => {
  const response = await api.post(`/connectors/${id}/toggle`, null, { params: { is_active: isActive } })
  return response.data
}

export const runHealthChecks = async () => {
  const response = await api.post('/connectors/health-check')
  return response.data
}

export const getConnectorsHealth = async () => {
  const response = await api.get('/connectors/health')
  return response.data
}

// ==================== Connector MidPoint Sync ====================

export const syncConnectorToMidpoint = async (id: string) => {
  const response = await api.post(`/connectors/${id}/sync-to-midpoint`)
  return response.data
}

export const getConnectorMidpointStatus = async (id: string) => {
  const response = await api.get(`/connectors/${id}/midpoint-status`)
  return response.data
}

export const testMidpointResource = async (id: string) => {
  const response = await api.post(`/connectors/${id}/test-midpoint-resource`)
  return response.data
}

export const deleteMidpointResource = async (id: string) => {
  const response = await api.delete(`/connectors/${id}/midpoint-resource`)
  return response.data
}

export const listMidpointResources = async () => {
  const response = await api.get('/connectors/midpoint/resources')
  return response.data
}

// ==================== MidPoint API ====================

// Users
export const getMidpointUsers = async () => {
  const response = await api.get('/midpoint/users')
  return response.data
}

export const getMidpointUser = async (userId: string) => {
  const response = await api.get(`/midpoint/users/${userId}`)
  return response.data
}

export const createMidpointUser = async (data: {
  username: string
  firstname: string
  lastname: string
  email?: string
  department?: string
  title?: string
  employee_id?: string
  password?: string
}) => {
  const response = await api.post('/midpoint/users', data)
  return response.data
}

export const updateMidpointUser = async (userId: string, data: {
  firstname?: string
  lastname?: string
  email?: string
  department?: string
  title?: string
}) => {
  const response = await api.put(`/midpoint/users/${userId}`, data)
  return response.data
}

export const deleteMidpointUser = async (userId: string) => {
  const response = await api.delete(`/midpoint/users/${userId}`)
  return response.data
}

export const disableMidpointUser = async (userId: string) => {
  const response = await api.post(`/midpoint/users/${userId}/disable`)
  return response.data
}

export const enableMidpointUser = async (userId: string) => {
  const response = await api.post(`/midpoint/users/${userId}/enable`)
  return response.data
}

// Roles
export const getMidpointRoles = async () => {
  const response = await api.get('/midpoint/roles')
  return response.data
}

export const assignMidpointRole = async (userId: string, roleId: string) => {
  const response = await api.post(`/midpoint/users/${userId}/roles/${roleId}`)
  return response.data
}

export const removeMidpointRole = async (userId: string, roleId: string) => {
  const response = await api.delete(`/midpoint/users/${userId}/roles/${roleId}`)
  return response.data
}

export const getMidpointUserRoles = async (userId: string) => {
  const response = await api.get(`/midpoint/users/${userId}/roles`)
  return response.data
}

// Resources
export const getMidpointResources = async () => {
  const response = await api.get('/midpoint/resources')
  return response.data
}

export const getMidpointUserShadows = async (userId: string) => {
  const response = await api.get(`/midpoint/users/${userId}/shadows`)
  return response.data
}

// Health
export const getMidpointHealth = async () => {
  const response = await api.get('/midpoint/health')
  return response.data
}

// ==================== Account Activation/Deactivation ====================

export const disableUserAccount = async (username: string, systems?: string[]) => {
  const params = systems ? { systems } : {}
  const response = await api.post(`/live/account/${username}/disable`, null, { params })
  return response.data
}

export const enableUserAccount = async (username: string, systems?: string[]) => {
  const params = systems ? { systems } : {}
  const response = await api.post(`/live/account/${username}/enable`, null, { params })
  return response.data
}

// ==================== Contract Management ====================

export const getExpiredContracts = async () => {
  const response = await api.get('/live/contracts/expired')
  return response.data
}

export const getExpiringContracts = async (days?: number) => {
  const params = days ? { days } : {}
  const response = await api.get('/live/contracts/expiring', { params })
  return response.data
}

export const getOdooEmployeesWithContracts = async () => {
  const response = await api.get('/live/odoo/employees-with-contracts')
  return response.data
}

// ==================== Contract Check Scheduler ====================

export const createContractCheck = async (data: {
  job_id: string
  hour?: number
  minute?: number
  enabled?: boolean
}) => {
  const response = await api.post('/scheduler/jobs/contract-check', data)
  return response.data
}

// ==================== User Management ====================

export interface GatewayUser {
  id: string
  username: string
  email: string
  full_name: string | null
  role: string
  roles: string[]
  is_active: boolean
  must_change_password: boolean
  created_at: string | null
  last_login: string | null
  locked_until: string | null
}

export interface ApprovalRole {
  name: string
  display_name: string
  description: string
  level: number
  category: 'access' | 'approval'
  assignable: boolean
  permissions: string[]
}

export const listGatewayUsers = async () => {
  const response = await api.get('/users/')
  return response.data as GatewayUser[]
}

export const getGatewayUser = async (username: string) => {
  const response = await api.get(`/users/${username}`)
  return response.data as GatewayUser
}

export const createGatewayUser = async (data: {
  username: string
  email: string
  password: string
  full_name?: string
  roles?: string[]
}) => {
  const response = await api.post('/users/', data)
  return response.data as GatewayUser
}

export const updateUserRoles = async (username: string, roles: string[]) => {
  const response = await api.put(`/users/${username}/roles`, roles)
  return response.data
}

export const deleteGatewayUser = async (username: string) => {
  const response = await api.delete(`/users/${username}`)
  return response.data
}

export const getAvailableRoles = async () => {
  const response = await api.get('/users/roles')
  return response.data as ApprovalRole[]
}

export const getUsersByRole = async (role: string) => {
  const response = await api.get(`/users/by-role/${role}`)
  return response.data as GatewayUser[]
}

export const resetGatewayUserPassword = async (username: string) => {
  const response = await api.post(`/users/${username}/reset-password`)
  return response.data as { username: string; temporary_password: string }
}

export const revokeGatewayUserSessions = async (username: string) => {
  const response = await api.post(`/users/${username}/revoke-sessions`)
  return response.data
}

export default api

// Reglages IA (fournisseur LLM, quota, embeddings)
export interface LlmProvider {
  name: string
  base_url: string
  model: string
  has_key: boolean
  structured_output: 'json_schema' | 'json_object'
  is_active: boolean
  updated_at: string | null
}

export interface AiSettings {
  active: { name: string; base_url: string; model: string; has_key: boolean; structured_output: string; local: boolean }
  providers: LlmProvider[]
  env_default: { base_url: string; model: string; has_key: boolean; structured_output: string }
  usage: {
    limits: Record<string, number>
    used: Record<string, number>
    ok_today: number
    failed_today: number
    exhausted: string[]
    // false : modele local, les limites du plan gratuit Groq ne s'appliquent pas
    applied: boolean
  }
  embeddings: {
    model: string | null
    dim: number | null
    vector_store: { status: string; dim?: number; points?: Record<string, number>; error?: string }
  }
  encryption_available: boolean
}

export const getAiSettings = async (): Promise<AiSettings> => {
  const response = await api.get('/ai/settings')
  return response.data
}

export const saveLlmProvider = async (
  name: string,
  body: { base_url: string; model: string; api_key?: string; structured_output: string }
) => {
  const response = await api.put(`/ai/providers/${name}`, body)
  return response.data
}

export const activateLlmProvider = async (name: string) => {
  const response = await api.post(`/ai/providers/${name}/activate`)
  return response.data
}

export const deleteLlmProvider = async (name: string) => {
  const response = await api.delete(`/ai/providers/${name}`)
  return response.data
}

export const testLlmProvider = async (): Promise<{
  ok: boolean
  message?: string
  error?: string
  provider?: string
  model?: string
  latency_ms?: number
  local?: boolean
  tools_ok?: boolean
  tools_latency_ms?: number
  tools_error?: string
}> => {
  // Un modele local peut mettre une minute a se charger en memoire au premier appel.
  const response = await api.post('/ai/test', undefined, { timeout: 400000 })
  return response.data
}

export const reindexVectors = async (): Promise<{ indexed: Record<string, number> }> => {
  const response = await api.post('/ai/reindex')
  return response.data
}

// --- Surveillance de nuit (IA niveau 2) ------------------------------------------

export type FindingKind =
  | 'dormant_account' | 'sod_conflict' | 'privilege_accumulation'
  | 'leaver_with_access' | 'audit_anomaly' | 'discrepancy'
export type FindingStatus = 'open' | 'dismissed' | 'action_opened' | 'resolved'

export interface Finding {
  id: string
  run_id: string | null
  kind: FindingKind
  kind_label: string
  severity: Severity
  priority: number
  rule_priority: number
  summary: string
  explanation: string | null
  details: Record<string, any>
  proposed_action: {
    type: 'open_request' | 'reconcile' | 'review'
    label: string
    request?: Record<string, any>
    choices?: string[]
    discrepancy_id?: string
  } | null
  status: FindingStatus
  operation_id: string | null
  decided_by: string | null
  comment: string | null
  detected_at: string | null
  last_seen_at: string | null
  resolved_at: string | null
}

export interface MonitoringRun {
  id: string
  status: 'running' | 'completed' | 'failed'
  triggered_by: string | null
  conclusion: {
    summary?: string
    degraded?: boolean
    model?: string | null
    provider?: string | null
    counts?: Record<string, number>
    by_severity?: Record<Severity, number>
    new?: number
    auto_resolved?: number
    error?: string
  }
  started_at: string | null
  finished_at: string | null
}

export const getMonitoringRuns = async (): Promise<MonitoringRun[]> => {
  const response = await api.get('/monitoring/runs')
  return response.data
}

export const runMonitoring = async (): Promise<MonitoringRun> => {
  const response = await api.post('/monitoring/run')
  return response.data
}

export const getFindings = async (status: FindingStatus | 'all' = 'open'): Promise<Finding[]> => {
  const response = await api.get('/monitoring/findings', { params: { status } })
  return response.data
}

export const dismissFinding = async (id: string, comment: string): Promise<Finding> => {
  const response = await api.post(`/monitoring/findings/${id}/dismiss`, { comment })
  return response.data
}

export const openFindingRequest = async (id: string, rolesToRemove?: string[]) => {
  const response = await api.post(`/monitoring/findings/${id}/open-request`,
    rolesToRemove ? { roles_to_remove: rolesToRemove } : {})
  return response.data as { finding: Finding; request: { id: string } }
}

// --- Copilote et enquetes (IA niveau 3) ----------------------------------------

export interface AgentStep {
  id: string
  tool: string
  arguments: Record<string, any>
  status: 'ok' | 'error' | 'refused'
  result: any
  suspicious?: boolean
}

export interface PlanAction {
  request_type: RequestType
  account_id?: string
  first_name?: string
  last_name?: string
  department?: string
  job_title?: string
  manager?: string
  start_date?: string
  roles?: string[]
  roles_to_remove?: string[]
  reason: string
  operation_id?: string
  finding_id?: string
  risk?: { score: number | null; level: RiskLevel | null; factors: string[]; sod_conflicts?: string[] }
}

export interface AgentRunResult {
  id: string
  kind: 'copilot' | 'investigation'
  goal: string
  user: string
  status: 'running' | 'completed' | 'degraded' | 'failed'
  steps: AgentStep[]
  conclusion: {
    summary?: string
    risk_score?: number | null
    attention_points?: string[]
    facts_cited?: string[]
    recommendation?: 'approve' | 'review' | 'reject' | 'none'
    degraded?: boolean
    model?: string | null
  }
  tokens: number
  started_at: string | null
  finished_at: string | null
  plan: { id: string; actions: PlanAction[]; status: 'proposed' | 'validated' | 'modified' | 'rejected';
          decided_by: string | null; decided_at: string | null } | null
}

export interface AgentSuggestion {
  key: string
  kind: string
  department: string
  finding_ids: string[]
  priority: number
  message: string
}

// Copilote et enquetes : jusqu'a 4 minutes avec un modele local (AGENT_MAX_SECONDS_LOCAL), plus la conclusion.
const AGENT_TIMEOUT_MS = 420000

export const askCopilot = async (message: string): Promise<AgentRunResult> => {
  const response = await api.post('/agent/copilot', { message }, { timeout: AGENT_TIMEOUT_MS })
  return response.data
}

export const investigateFinding = async (findingId: string): Promise<AgentRunResult> => {
  const response = await api.post('/agent/investigate', { finding_id: findingId }, { timeout: AGENT_TIMEOUT_MS })
  return response.data
}

export const getAgentRuns = async (): Promise<AgentRunResult[]> => {
  const response = await api.get('/agent/runs')
  return response.data
}

export const validatePlan = async (planId: string, actions?: PlanAction[]): Promise<AgentRunResult> => {
  const response = await api.post(`/agent/plans/${planId}/validate`, actions ? { actions } : {})
  return response.data
}

export const rejectPlan = async (planId: string): Promise<AgentRunResult> => {
  const response = await api.post(`/agent/plans/${planId}/reject`)
  return response.data
}

export const getAgentSuggestions = async (): Promise<AgentSuggestion[]> => {
  const response = await api.get('/agent/suggestions')
  return response.data
}

export const planFromSuggestion = async (findingIds: string[]): Promise<AgentRunResult> => {
  const response = await api.post('/agent/suggestions/plan', { finding_ids: findingIds })
  return response.data
}
