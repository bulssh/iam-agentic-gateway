/**
 * Workflows.tsx - Demandes d'acces et approbations, tout dans la console.
 *
 * Onglets :
 *   - A valider : la file de l'approbateur (son niveau, hors ses propres demandes)
 *   - Demandes  : toutes les demandes, creation d'une arrivee, mutation, depart
 *                 ou demande d'acces ponctuelle
 *   - Circuits  : niveaux d'approbation de chaque type de demande
 * Le detail d'une demande montre ses niveaux, les decisions et le resultat.
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AccessRequestDetail,
  RequestType,
  RiskAssessment,
  RiskLevel,
  WorkflowInstance,
  approveWorkflow,
  cancelWorkflow,
  createAccessRequest,
  getAccessRequest,
  getPendingApprovals,
  getRequestRisk,
  rerunRequestRisk,
  getWorkflowConfigs,
  listAccessRequests,
  rejectWorkflow,
  retryAccessRequest,
} from '../lib/api'
import { useAuthStore } from '../store/auth'
import { AlertTriangle, Bot, CheckCircle, Clock, GitPullRequest, Plus, RefreshCw, XCircle } from 'lucide-react'

const TYPE_LABELS: Record<RequestType, string> = {
  get joiner() { return i18n.t('pages.workflows.joiner') },
  get mover() { return i18n.t('pages.workflows.mover') },
  get leaver() { return i18n.t('pages.workflows.leaver') },
  get access() { return i18n.t('pages.workflows.access') },
}

const STATUS_LABELS: Record<string, { label: string; className: string }> = {
  AWAITING_APPROVAL: { get label() { return i18n.t('workflows.pending') }, className: 'badge-warning' },
  APPROVED: { get label() { return i18n.t('pages.workflows.approvedStatus') }, className: 'badge-info' },
  IN_PROGRESS: { get label() { return i18n.t('pages.workflows.inProgress') }, className: 'badge-info' },
  SUCCESS: { get label() { return i18n.t('pages.workflows.success') }, className: 'badge-success' },
  FAILED: { get label() { return i18n.t('pages.workflows.failed') }, className: 'badge-danger' },
  ROLLED_BACK: { get label() { return i18n.t('pages.workflows.rolledBack') }, className: 'badge-danger' },
  REJECTED: { get label() { return i18n.t('pages.workflows.closed') }, className: 'badge-danger' },
}

// Avancement d'un circuit termine (statut du workflow, pas de l'operation).
const WORKFLOW_PROGRESS: Record<string, string> = {
  get approved() { return i18n.t('workflows.approved') },
  get rejected() { return i18n.t('pages.workflows.rejected') },
  get cancelled() { return i18n.t('pages.workflows.cancelled') },
  get expired() { return i18n.t('pages.workflows.expired') },
}

const errorMessage = (err: any) => {
  const detail = err?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((d: any) => d.msg).join(', ')
  return detail || i18n.t('pages.workflows.unexpected')
}


function StatusBadge({ status }: { status: string }) {
  const s = STATUS_LABELS[status] || { label: status, className: 'badge' }
  return <span className={s.className}>{s.label}</span>
}

function Levels({ instance, decisions }: { instance: WorkflowInstance; decisions: AccessRequestDetail['decisions'] }) {
  const { t } = useTranslation()
  return (
    <ol className="space-y-2">
      {instance.levels.map((level) => {
        const decision = decisions.find((d) => d.level === level.level)
        const current = instance.status === 'pending' && instance.current_level === level.level
        return (
          <li key={level.level} className="flex items-start gap-3 text-sm">
            {decision?.decision === 'approved' ? (
              <CheckCircle className="w-5 h-5 text-green-600 dark:text-green-400 shrink-0" />
            ) : decision?.decision === 'rejected' ? (
              <XCircle className="w-5 h-5 text-red-600 dark:text-red-400 shrink-0" />
            ) : (
              <Clock className={`w-5 h-5 shrink-0 ${current ? 'text-amber-500' : 'text-gray-300 dark:text-gray-500'}`} />
            )}
            <div>
              <div className="font-medium">
                {t('workflows.level')}{' '}{level.level} : {level.name}
                {current && <span className="ml-2 text-amber-600 dark:text-amber-400">{t('pages.workflows.waiting')}</span>}
              </div>
              {decision && (
                <div className="text-gray-500 dark:text-gray-400">
                  {decision.decision === 'approved' ? t('workflows.approved') : t('pages.workflows.rejected')}{' '}{t('pages.workflows.by')}{' '}{decision.approver}, {formatLocalDate(decision.decided_at)}
                  {decision.comments && <span className="italic"> : « {decision.comments} »</span>}
                </div>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

const RISK_STYLES: Record<RiskLevel, { label: string; className: string }> = {
  low: { get label() { return i18n.t('pages.workflows.low') }, className: 'bg-green-100 dark:bg-green-900/40 text-green-800 dark:text-green-300' },
  medium: { get label() { return i18n.t('pages.workflows.medium') }, className: 'bg-yellow-100 dark:bg-yellow-900/40 text-yellow-800 dark:text-yellow-300' },
  high: { get label() { return i18n.t('pages.workflows.high') }, className: 'bg-orange-100 dark:bg-orange-900/40 text-orange-800 dark:text-orange-300' },
  critical: { get label() { return i18n.t('pages.workflows.critical') }, className: 'bg-red-100 dark:bg-red-900/40 text-red-800 dark:text-red-300' },
}

const RECOMMENDATIONS: Record<RiskAssessment['recommendation'], string> = {
  get approve() { return i18n.t('pages.workflows.recommendApprove') },
  get review() { return i18n.t('pages.workflows.recommendReview') },
  get reject() { return i18n.t('pages.workflows.recommendReject') },
}

function RiskBadge({ score, level }: { score: number; level: RiskLevel }) {
  const { t } = useTranslation()
  const s = RISK_STYLES[level]
  return <span className={`px-2 py-0.5 rounded text-xs font-medium ${s.className}`}>{t('pages.workflows.risk')}{' '}{s.label} {score}</span>
}

/** Analyse du copilote : un avis, jamais une decision. */
function RiskPanel({ operationId, canRerun }: { operationId: string; canRerun: boolean }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data, isLoading, isError } = useQuery({
    queryKey: ['requestRisk', operationId],
    queryFn: () => getRequestRisk(operationId),
    // L'analyse tourne en tache de fond juste apres la creation : on la guette quelques secondes.
    refetchInterval: (q) => (q.state.data === null && q.state.dataUpdateCount < 10 ? 2000 : false),
  })
  const rerun = useMutation({
    mutationFn: () => rerunRequestRisk(operationId),
    onSuccess: (r) => {
      queryClient.setQueryData(['requestRisk', operationId], r)
      queryClient.invalidateQueries({ queryKey: ['pendingApprovals'] })
    },
  })

  return (
    <div className="border-t pt-4 space-y-3">
      <div className="flex justify-between items-center">
        <h3 className="font-semibold flex items-center gap-2"><Bot className="w-4 h-4 text-blue-500 dark:text-blue-400" />{' '}{t('pages.workflows.riskAnalysis')}</h3>
        {canRerun && (
          <button className="text-xs text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50" disabled={rerun.isPending} onClick={() => rerun.mutate()}>
            {rerun.isPending ? t('pages.workflows.checking') : t('pages.workflows.rerunRisk')}
          </button>
        )}
      </div>
      {isLoading && <p className="text-sm text-gray-500 dark:text-gray-400">{t('common.loading')}</p>}
      {isError && <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.workflows.analysisDenied')}</p>}
      {data === null && <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.workflows.analysisPending')}</p>}
      {data && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <RiskBadge score={data.score} level={data.level} />
            <span className="text-sm text-gray-700 dark:text-gray-200">{RECOMMENDATIONS[data.recommendation]}</span>
            {data.degraded && <span className="badge-warning">{t('pages.workflows.fallback')}</span>}
          </div>
          {data.sod_conflicts.length > 0 && (
            <div className="bg-red-50 dark:bg-red-900/40 text-red-800 dark:text-red-300 p-3 rounded text-sm space-y-1">
              {data.sod_conflicts.map((c, i) => (
                <div key={i} className="flex gap-2"><AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />{' '}{t('pages.workflows.sod')}{' '}{c.rule} ({c.severity})</div>
              ))}
            </div>
          )}
          <p className="text-sm whitespace-pre-line">{data.justification}</p>
          {data.attention_points.length > 0 && (
            <ul className="text-sm list-disc pl-5 text-orange-800 dark:text-orange-300">
              {data.attention_points.map((a, i) => <li key={i}>{a}</li>)}
            </ul>
          )}
          <details className="text-sm">
            <summary className="cursor-pointer text-gray-600 dark:text-gray-300">{t('pages.workflows.evidence', { count: data.facts.length, score: data.rule_score ?? '-' })}</summary>
            <ul className="mt-2 space-y-1">
              {data.facts.map((f) => (
                <li key={f.id} className={f.cited ? 'font-medium' : 'text-gray-500 dark:text-gray-400'}>
                  {f.id} {f.cited && t('pages.workflows.cited')} : {typeof f.text === 'string' ? f.text : JSON.stringify(f.text)}
                </li>
              ))}
            </ul>
            <ul className="mt-2 text-gray-600 dark:text-gray-300">
              {data.rule_factors.map((r) => <li key={r.code}>+{r.points} {r.label}</li>)}
            </ul>
          </details>
          <p className="text-xs text-gray-400">
            {data.degraded ? t('pages.workflows.ruleBased') : t('pages.workflows.modelInfo', { model: data.llm_model, provider: data.llm_provider })}, {formatLocalDate(data.created_at)}{t('pages.workflows.humanDecision')}
          </p>
        </>
      )}
    </div>
  )
}

function RequestDetail({ operationId, onClose }: { operationId: string; onClose: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { user, can } = useAuthStore()
  const [comments, setComments] = useState('')
  const [error, setError] = useState('')
  const { data } = useQuery({ queryKey: ['accessRequest', operationId], queryFn: () => getAccessRequest(operationId) })

  const refresh = () => {
    setError('')
    setComments('')
    // Le statut change partout (liste, tableau de bord, identites) : tout est relu.
    queryClient.invalidateQueries()
  }
  const decide = useMutation({
    mutationFn: ({ approve }: { approve: boolean }) =>
      approve ? approveWorkflow(data!.workflow!.id, comments || undefined) : rejectWorkflow(data!.workflow!.id, comments),
    onSuccess: refresh,
    onError: (e) => setError(errorMessage(e)),
  })
  const cancel = useMutation({ mutationFn: () => cancelWorkflow(data!.workflow!.id), onSuccess: refresh, onError: (e) => setError(errorMessage(e)) })
  const retry = useMutation({ mutationFn: () => retryAccessRequest(operationId), onSuccess: refresh, onError: (e) => setError(errorMessage(e)) })

  if (!data) return null
  const wf = data.workflow
  const attrs = data.input_attributes
  const isRequester = data.requested_by === user?.username
  const roles = user?.roles || []
  const canDecide =
    wf?.status === 'pending' && !isRequester && can('workflow:approve') &&
    (roles.includes('admin') ||
      (wf.current_level_role !== null && roles.includes(wf.current_level_role) &&
        (wf.current_level_role !== 'manager' || wf.request_data.manager === user?.username)))

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white dark:bg-gray-900 rounded-xl p-6 w-full max-w-2xl max-h-[90vh] overflow-y-auto space-y-4" onClick={(e) => e.stopPropagation()}>
        <div className="flex justify-between items-start">
          <div>
            <h2 className="text-lg font-semibold">{TYPE_LABELS[data.request_type]} : {data.account_id}</h2>
            <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.workflows.requestedBy')}{' '}{data.requested_by}, {formatLocalDate(data.created_at)}</p>
          </div>
          <StatusBadge status={data.status} />
        </div>

        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
          {Object.entries(attrs)
            .filter(([k, v]) => !['request_type', 'account_id', 'target_attributes', 'rule_errors', 'current'].includes(k) && (typeof v !== 'object' || Array.isArray(v)))
            .map(([k, v]) => (
              <div key={k}>
                <dt className="text-gray-500 dark:text-gray-400">{k}</dt>
                <dd className="font-medium break-words">{Array.isArray(v) ? v.join(', ') || '-' : String(v)}</dd>
              </div>
            ))}
        </dl>

        {attrs.target_attributes && (
          <details className="text-sm border-t pt-3">
            <summary className="cursor-pointer font-semibold">{t('pages.workflows.computedAttributes')}</summary>
            <div className="grid md:grid-cols-2 gap-2 mt-2">
              {Object.entries(attrs.target_attributes as Record<string, Record<string, string>>).map(([target, values]) => (
                <div key={target} className="border rounded p-2">
                  <div className="font-medium uppercase text-xs text-gray-500 dark:text-gray-400">{target}</div>
                  {Object.entries(values).map(([k, v]) => <div key={k}><span className="font-mono text-gray-500 dark:text-gray-400">{k}</span> = {v}</div>)}
                </div>
              ))}
            </div>
          </details>
        )}

        {wf && (
          <div className="border-t pt-4">
            <h3 className="font-semibold mb-2">{t('workflows.approvalChain')}</h3>
            <Levels instance={wf} decisions={data.decisions} />
            {wf.status === 'expired' && <p className="text-sm text-red-600 dark:text-red-400 mt-2">{t('pages.workflows.expiredDetail')}</p>}
            {wf.status === 'cancelled' && <p className="text-sm text-gray-600 dark:text-gray-300 mt-2">{t('pages.workflows.cancelledBy')}{' '}{wf.closed_by}.</p>}
          </div>
        )}

        {can('risk:read') ? (
          <RiskPanel operationId={operationId} canRerun={can('risk:read') && can('workflow:approve')} />
        ) : null}

        <TargetsReport result={data.execution_result} />

        {data.error_message && (
          <div className={`${data.status === 'APPROVED' ? 'bg-amber-50 text-amber-800 dark:text-amber-300' : 'bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300'} p-3 rounded text-sm`}>
            {data.error_message}
          </div>
        )}
        {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-3 rounded text-sm">{error}</div>}

        {canDecide && (
          <div className="border-t pt-4 space-y-2">
            <textarea className="input" rows={2} placeholder={t('pages.workflows.comment')}
              value={comments} onChange={(e) => setComments(e.target.value)} />
            <div className="flex gap-2 justify-end">
              <button className="btn-danger" disabled={decide.isPending} onClick={() => decide.mutate({ approve: false })}>{t('pages.workflows.reject')}</button>
              <button className="btn-primary" disabled={decide.isPending} onClick={() => decide.mutate({ approve: true })}>{t('pages.workflows.approve')}</button>
            </div>
          </div>
        )}
        {wf?.status === 'pending' && isRequester && (
          <p className="text-sm text-gray-500 dark:text-gray-400 border-t pt-4">{t('pages.workflows.selfApproval')}</p>
        )}

        <div className="flex justify-end gap-2">
          {wf?.status === 'pending' && (isRequester || can('workflow:admin')) && (
            <button className="btn-secondary" onClick={() => confirm(t('pages.workflows.cancelPrompt')) && cancel.mutate()}>{t('pages.workflows.cancelRequest')}</button>
          )}
          {(data.status === 'FAILED' || data.status === 'ROLLED_BACK') && can('identities:write') && (
            <button className="btn-secondary" disabled={retry.isPending} onClick={() => retry.mutate()}>
              {retry.isPending ? t('pages.workflows.executing') : t('pages.workflows.retryExecution')}
            </button>
          )}
          <button className="btn-secondary" onClick={onClose}>{t('common.close')}</button>
        </div>
      </div>
    </div>
  )
}

const EMPTY_FORM = {
  request_type: 'joiner' as RequestType,
  account_id: '', first_name: '', last_name: '', email: '', department: '', job_title: '',
  manager: '', start_date: '', roles: '', roles_to_remove: '', justification: '',
}

function NewRequestForm({ onCreated, onClose }: { onCreated: (id: string) => void; onClose: () => void }) {
  const { t } = useTranslation()
  const [form, setForm] = useState(EMPTY_FORM)
  const [error, setError] = useState('')
  const create = useMutation({
    mutationFn: createAccessRequest,
    onSuccess: (r) => onCreated(r.id),
    onError: (e) => setError(errorMessage(e)),
  })
  const requestType = form.request_type
  const field = (name: keyof typeof EMPTY_FORM, label: string, required = false, type = 'text') => (
    <input className="input" type={type} aria-label={label} placeholder={label + (required ? ' *' : '')} required={required}
      value={form[name]} onChange={(e) => setForm({ ...form, [name]: e.target.value })} />
  )
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    const list = (v: string) => v.split(',').map((x) => x.trim()).filter(Boolean)
    const payload: Record<string, string | string[]> = {
      request_type: requestType,
      roles: requestType === 'leaver' ? [] : list(form.roles),
      roles_to_remove: requestType === 'mover' ? list(form.roles_to_remove) : [],
    }
    const fields: (keyof typeof EMPTY_FORM)[] = ['account_id', 'justification']
    if (requestType === 'joiner') fields.push('first_name', 'last_name', 'email', 'start_date')
    if (requestType === 'joiner' || requestType === 'mover') fields.push('department', 'job_title', 'manager')
    for (const k of fields) {
      if (form[k].trim()) payload[k] = form[k].trim()
    }
    create.mutate(payload)
  }

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <form className="bg-white dark:bg-gray-900 rounded-xl p-6 w-full max-w-lg max-h-[90vh] overflow-y-auto space-y-3" onSubmit={submit}>
        <h2 className="text-lg font-semibold">{t('pages.workflows.createRequest')}</h2>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(TYPE_LABELS) as RequestType[]).map((type) => (
            <button type="button" key={type} onClick={() => setForm({ ...form, request_type: type })}
              className={`px-3 py-1 rounded-lg text-sm ${requestType === type ? 'bg-blue-600 text-white' : 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200'}`}>
              {TYPE_LABELS[type]}
            </button>
          ))}
        </div>
        {requestType === 'joiner' ? (
          <>
            <div className="grid grid-cols-2 gap-2">
              {field('first_name', t('users.firstname'), true)}
              {field('last_name', t('common.name'), true)}
            </div>
            {field('account_id', t('pages.workflows.defaultAccount'))}
            {field('email', t('common.email'))}
          </>
        ) : (
          field('account_id', t('pages.workflows.account'), true)
        )}
        {(requestType === 'joiner' || requestType === 'mover') && (
          <div className="grid grid-cols-2 gap-2">
            {field('department', requestType === 'mover' ? t('pages.workflows.newDepartment') : t('pages.workflows.department'), requestType === 'joiner')}
            {field('job_title', requestType === 'mover' ? t('pages.workflows.newTitle') : t('pages.workflows.jobTitle'), requestType === 'joiner')}
          </div>
        )}
        {requestType === 'joiner' && (
          <div className="grid grid-cols-2 gap-2">
            {field('manager', t('pages.workflows.manager'), true)}
            {field('start_date', t('pages.workflows.startDate'), false, 'date')}
          </div>
        )}
        {requestType !== 'leaver' && field('roles', requestType === 'access' ? t('pages.workflows.requestedRoles') : t('pages.workflows.grantRoles'), requestType === 'access')}
        {requestType === 'mover' && field('manager', t('pages.workflows.newManager'))}
        {requestType === 'mover' && field('roles_to_remove', t('pages.workflows.formerRoles'))}
        <textarea className="input" rows={2} placeholder={t('pages.workflows.justification') + (requestType === 'access' ? ' *' : '')} required={requestType === 'access'}
          value={form.justification} onChange={(e) => setForm({ ...form, justification: e.target.value })} />
        {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-3 rounded text-sm">{error}</div>}
        <p className="text-xs text-gray-500 dark:text-gray-400">{t('pages.workflows.approvalHint')}</p>
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>{t('common.cancel')}</button>
          <button type="submit" className="btn-primary" disabled={create.isPending}>{t('pages.workflows.submit')}</button>
        </div>
      </form>
    </div>
  )
}

export default function Workflows() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const can = useAuthStore((s) => s.can)
  const canApprove = can('workflow:approve')
  const [tab, setTab] = useState<'queue' | 'requests' | 'configs'>(canApprove ? 'queue' : 'requests')
  const [selected, setSelected] = useState<string | null>(null)
  const [showForm, setShowForm] = useState(false)

  const queue = useQuery({ queryKey: ['pendingApprovals'], queryFn: getPendingApprovals, enabled: canApprove })
  const requests = useQuery({ queryKey: ['accessRequests'], queryFn: () => listAccessRequests() })
  const configs = useQuery({ queryKey: ['workflowConfigs'], queryFn: getWorkflowConfigs, enabled: tab === 'configs' })

  const tabs = [
    ...(canApprove ? [{ id: 'queue' as const, label: t('pages.workflows.queue', { count: queue.data?.length ?? 0 }) }] : []),
    { id: 'requests' as const, label: t('pages.workflows.requests') },
    { id: 'configs' as const, label: t('pages.workflows.circuits') },
  ]

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <GitPullRequest className="w-7 h-7 text-blue-500 dark:text-blue-400" />
            {t('pages.workflows.title')}
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">{t('pages.workflows.description')}</p>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary flex items-center gap-2" onClick={() => queryClient.invalidateQueries()}>
            <RefreshCw className="w-4 h-4" />{' '}{t('common.refresh')}
          </button>
          {can('workflow:open') && (
            <button className="btn-primary flex items-center gap-2" onClick={() => setShowForm(true)}>
              <Plus className="w-4 h-4" />{' '}{t('pages.workflows.createRequest')}
            </button>
          )}
        </div>
      </div>

      <div className="flex gap-2 border-b">
        {tabs.map((t) => (
          <button key={t.id} onClick={() => setTab(t.id)}
            className={`px-4 py-2 -mb-px border-b-2 text-sm ${tab === t.id ? 'border-blue-600 text-blue-700 dark:text-blue-300 font-medium' : 'border-transparent text-gray-500 dark:text-gray-400'}`}>
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'queue' && (
        <div className="card p-0 divide-y">
          {(queue.data || []).length === 0 && <p className="p-6 text-gray-500 dark:text-gray-400 text-sm">{t('pages.workflows.emptyQueue')}</p>}
          {(queue.data || []).map((wf) => (
            <button key={wf.id} className="w-full text-left p-4 hover:bg-gray-50 dark:hover:bg-gray-700 flex justify-between items-center"
              onClick={() => setSelected(wf.operation_id)}>
              <div>
                <div className="font-medium">
                  {TYPE_LABELS[wf.request_type]} : {wf.request_data.first_name ? `${wf.request_data.first_name} ${wf.request_data.last_name}` : wf.request_data.account_id}
                </div>
                <div className="text-sm text-gray-500 dark:text-gray-400">
                  {t('pages.workflows.queueEntry', {
                    level: wf.current_level, total: wf.total_levels, name: wf.current_level_name,
                    user: wf.requested_by, date: formatLocalDate(wf.started_at),
                  })}
                </div>
              </div>
              <div className="flex flex-col items-end gap-1">
                {wf.risk && <RiskBadge score={wf.risk.score} level={wf.risk.level} />}
                <span className="text-xs text-gray-400">{t('pages.workflows.deadline')}{' '}{formatLocalDate(wf.expires_at)}</span>
              </div>
            </button>
          ))}
        </div>
      )}

      {tab === 'requests' && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-800 text-left text-gray-500 dark:text-gray-400">
              <tr>
                <th className="px-4 py-3">{t('audit.type')}</th>
                <th className="px-4 py-3">{t('pages.workflows.person')}</th>
                <th className="px-4 py-3">{t('pages.workflows.requester')}</th>
                <th className="px-4 py-3">{t('pages.workflows.progress')}</th>
                <th className="px-4 py-3">{t('common.status')}</th>
                <th className="px-4 py-3">{t('workflows.date')}</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {(requests.data || []).map((r) => (
                <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 cursor-pointer" onClick={() => setSelected(r.id)}>
                  <td className="px-4 py-3">{TYPE_LABELS[r.request_type]}</td>
                  <td className="px-4 py-3">
                    <div className="font-medium">{r.display_name}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400">{r.account_id}</div>
                  </td>
                  <td className="px-4 py-3">{r.requested_by}</td>
                  <td className="px-4 py-3">
                    {r.workflow_status === 'pending' ? t('pages.workflows.progressLevel', { current: r.current_level, total: r.total_levels }) : (WORKFLOW_PROGRESS[r.workflow_status] || r.workflow_status || '-')}
                  </td>
                  <td className="px-4 py-3"><StatusBadge status={r.status} /></td>
                  <td className="px-4 py-3 text-gray-500 dark:text-gray-400">{formatLocalDate(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {(requests.data || []).length === 0 && <p className="p-6 text-gray-500 dark:text-gray-400 text-sm">{t('pages.workflows.empty')}</p>}
        </div>
      )}

      {tab === 'configs' && (
        <div className="grid md:grid-cols-2 gap-4">
          {(configs.data || []).map((c) => (
            <div key={c.request_type} className="card">
              <h3 className="font-semibold">{TYPE_LABELS[c.request_type]}</h3>
              <p className="text-sm text-gray-500 dark:text-gray-400 mb-3">{c.description}</p>
              <ol className="text-sm space-y-1">
                {c.levels.map((l) => (
                  <li key={l.level}>{t('pages.workflows.approvalLevel', { level: l.level, name: l.name, role: l.role, timeout: l.timeout_hours })}</li>
                ))}
              </ol>
            </div>
          ))}
        </div>
      )}

      {selected && <RequestDetail operationId={selected} onClose={() => setSelected(null)} />}
      {showForm && (
        <NewRequestForm
          onClose={() => setShowForm(false)}
          onCreated={(id) => {
            setShowForm(false)
            queryClient.invalidateQueries({ queryKey: ['accessRequests'] })
            setTab('requests')
            setSelected(id)
          }}
        />
      )}
    </div>
  )
}

// Resultat de l'execution : comptes et droits ecrits dans chaque systeme cible
function TargetsReport({ result }: { result: unknown }) {
  const { t } = useTranslation()
  let parsed: any = result
  if (typeof result === 'string') {
    try { parsed = JSON.parse(result) } catch { parsed = null }
  }
  if (!parsed || typeof parsed !== 'object') return null
  const rows: [string, string][] = []
  if (parsed.midpoint || parsed.assigned_roles) {
    const roles = (parsed.assigned_roles || []).join(', ')
    rows.push([t('pages.workflows.midpointTargets'), roles ? t('pages.workflows.assignedRoles', { roles: roles }) : t('pages.workflows.identityUpdated')])
  }
  for (const [system, state] of Object.entries((parsed.targets || {}) as Record<string, string>)) {
    rows.push([system, String(state)])
  }
  if (rows.length === 0) return null
  return (
    <div className="border-t pt-4">
      <h3 className="font-semibold mb-2">{t('pages.workflows.targetAccounts')}</h3>
      <div className="text-sm space-y-1">
        {rows.map(([system, state]) => (
          <div key={system} className="flex gap-2">
            <span className="font-mono uppercase text-xs text-gray-500 dark:text-gray-400 w-32 shrink-0">{system}</span>
            <span className={state.startsWith(t('pages.workflows.notApplied')) ? 'text-amber-700 dark:text-amber-300' : ''}>{state}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
