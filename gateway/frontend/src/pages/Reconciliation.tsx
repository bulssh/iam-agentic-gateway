/**
 * Reconciliation.tsx - La reference (miroir des identites) face aux systemes reels.
 *
 * - Lancer une comparaison : connecteurs en direct, ou instantane JSON importe
 *   (jeu synthetique : datasets/synthetic/target_accounts.json).
 * - Historique des executions (persiste en base).
 * - Ecarts tries par gravite, filtrables, avec l'action recommandee.
 * - Resolution : creer, importer, desactiver, supprimer, retirer, accorder,
 *   mettre a jour ou ignorer (commentaire obligatoire). Chaque action est tracee.
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle, FileUp, Play, RefreshCw, Scale, XCircle } from 'lucide-react'
import {
  Discrepancy,
  ResolutionAction,
  Severity,
  getDiscrepancies,
  getReconciliationJobs,
  getReconciliationSummary,
  resolveDiscrepancy,
  startReconciliation,
} from '../lib/api'
import { useAuthStore } from '../store/auth'

const SYSTEMS = ['ldap', 'odoo', 'intranet', 'keycloak', 'midpoint']

const SEVERITY: Record<Severity, { label: string; className: string }> = {
  critical: { get label() { return i18n.t('pages.reconciliation.critical') }, className: 'bg-red-600 text-white' },
  high: { get label() { return i18n.t('pages.reconciliation.high') }, className: 'bg-orange-100 dark:bg-orange-900/40 text-orange-800 dark:text-orange-300' },
  medium: { get label() { return i18n.t('pages.reconciliation.medium') }, className: 'bg-yellow-100 dark:bg-yellow-900/40 text-yellow-800 dark:text-yellow-300' },
  low: { get label() { return i18n.t('pages.reconciliation.low') }, className: 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200' },
}

const TYPE_LABELS: Record<string, string> = {
  get leaver_still_active() { return i18n.t('pages.reconciliation.activeLeaver') },
  get orphan_account() { return i18n.t('pages.reconciliation.orphan') },
  get disabled_still_active() { return i18n.t('pages.reconciliation.disabledIdentity') },
  get excess_entitlement() { return i18n.t('pages.reconciliation.extraEntitlement') },
  get missing_account() { return i18n.t('pages.reconciliation.missingAccount') },
  get missing_entitlement() { return i18n.t('pages.reconciliation.missingEntitlement') },
  get attribute_mismatch() { return i18n.t('pages.reconciliation.attributeMismatch') },
}

const ACTION_LABELS: Record<ResolutionAction, string> = {
  get create() { return i18n.t('pages.reconciliation.createAccount') },
  get import() { return i18n.t('pages.reconciliation.import') },
  get disable() { return i18n.t('pages.reconciliation.disableAccount') },
  get delete() { return i18n.t('pages.reconciliation.deleteAccount') },
  get revoke() { return i18n.t('pages.reconciliation.revoke') },
  get grant() { return i18n.t('pages.reconciliation.grant') },
  get update() { return i18n.t('pages.reconciliation.update') },
  get ignore() { return i18n.t('pages.reconciliation.ignore') },
}

const STATUS_LABELS: Record<Discrepancy['status'], string> = {
  get open() { return i18n.t('pages.reconciliation.open') },
  get resolved() { return i18n.t('pages.reconciliation.resolved') },
  get ignored() { return i18n.t('pages.reconciliation.ignored') },
  get failed() { return i18n.t('pages.reconciliation.failed') },
}

function describe(d: Discrepancy): string {
  const exp = d.expected ?? {}
  const act = d.actual ?? {}
  switch (d.discrepancy_type) {
    case 'excess_entitlement':
      return i18n.t('pages.reconciliation.currentEntitlement', { entitlement: act.entitlement })
    case 'missing_entitlement':
      return i18n.t('pages.reconciliation.expectedEntitlement', { entitlement: exp.entitlement })
    case 'attribute_mismatch':
      return i18n.t('pages.reconciliation.differentEmail', { expected: exp.email, actual: act.email })
    case 'leaver_still_active':
    case 'disabled_still_active':
      return i18n.t('pages.reconciliation.identityStatus', { status: exp.status })
    case 'orphan_account':
      return Array.isArray(act.entitlements) && act.entitlements.length
        ? i18n.t('pages.reconciliation.orphanRights', { entitlements: (act.entitlements as string[]).join(', ') })
        : i18n.t('pages.reconciliation.noIdentity')
    case 'missing_account':
      return Array.isArray(exp.entitlements) ? i18n.t('pages.reconciliation.expectedRights', { entitlements: (exp.entitlements as string[]).join(', ') }) : ''
    default:
      return ''
  }
}

export default function Reconciliation() {
  const { t } = useTranslation()
  const can = useAuthStore((s) => s.can)
  const queryClient = useQueryClient()
  const fileInput = useRef<HTMLInputElement>(null)

  const [targets, setTargets] = useState<string[]>(['ldap', 'odoo'])
  const [snapshot, setSnapshot] = useState<{ name: string; data: Record<string, unknown[]> } | null>(null)
  const [snapshotError, setSnapshotError] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [status, setStatus] = useState<string>('open')
  const [severity, setSeverity] = useState<string>('')
  const [selected, setSelected] = useState<Discrepancy | null>(null)
  const [comment, setComment] = useState('')

  const summary = useQuery({ queryKey: ['reconSummary'], queryFn: getReconciliationSummary, refetchInterval: 30000 })
  const jobs = useQuery({ queryKey: ['reconJobs'], queryFn: getReconciliationJobs })
  const currentJob = jobId ?? summary.data?.last_job?.id ?? null

  const discrepancies = useQuery({
    queryKey: ['discrepancies', currentJob, status, severity],
    queryFn: () =>
      getDiscrepancies({
        job_id: currentJob ?? undefined,
        status: status || undefined,
        severity: severity || undefined,
      }),
    enabled: !!currentJob,
  })

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['reconSummary'] })
    queryClient.invalidateQueries({ queryKey: ['reconJobs'] })
    queryClient.invalidateQueries({ queryKey: ['discrepancies'] })
  }

  const start = useMutation({
    mutationFn: () => startReconciliation(targets, snapshot?.data),
    onSuccess: (job) => {
      setJobId(job.id)
      refresh()
    },
  })

  const resolve = useMutation({
    mutationFn: ({ id, action }: { id: string; action: ResolutionAction }) =>
      resolveDiscrepancy(id, action, comment || undefined),
    onSuccess: (d) => {
      setSelected(d)
      setComment('')
      refresh()
    },
  })

  const onFile = async (file: File) => {
    setSnapshotError(null)
    try {
      const parsed = JSON.parse(await file.text())
      const data: Record<string, unknown[]> = {}
      for (const [key, value] of Object.entries(parsed)) {
        if (!key.startsWith('_') && Array.isArray(value)) data[key] = value
      }
      if (Object.keys(data).length === 0) throw new Error(t('pages.reconciliation.noSystem'))
      setSnapshot({ name: file.name, data })
      setTargets(Object.keys(data).filter((k) => SYSTEMS.includes(k)))
    } catch (e) {
      setSnapshot(null)
      setSnapshotError(t('pages.reconciliation.badSnapshot', { error: (e as Error).message }))
    }
  }

  const errorMessage = (err: unknown) =>
    (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? t('pages.reconciliation.actionFailed')

  const openBySeverity = summary.data?.open_by_severity ?? {}

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <Scale className="w-8 h-8 text-gray-400" />
            {t('nav.reconciliation')}
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">{t('pages.reconciliation.description')}</p>
        </div>
        <button onClick={refresh} className="btn-secondary flex items-center gap-2">
          <RefreshCw className="w-4 h-4" />{' '}{t('common.refresh')}
        </button>
      </div>

      {/* Ecarts ouverts par gravite */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
        <div className="card">
          <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.reconciliation.openDiscrepancies')}</p>
          <p className="text-2xl font-bold">{summary.data?.open_total ?? '-'}</p>
        </div>
        {(Object.keys(SEVERITY) as Severity[]).map((s) => (
          <button
            key={s}
            onClick={() => setSeverity(severity === s ? '' : s)}
            className={`card text-left ${severity === s ? 'ring-2 ring-primary-500' : ''}`}
          >
            <p className="text-sm text-gray-500 dark:text-gray-400">{SEVERITY[s].label}</p>
            <p className="text-2xl font-bold">{openBySeverity[s] ?? 0}</p>
          </button>
        ))}
      </div>

      {can('reconcile:run') && (
        <div className="card space-y-4">
          <h2 className="font-semibold">{t('pages.reconciliation.newComparison')}</h2>
          <div className="flex flex-wrap gap-3">
            {SYSTEMS.map((s) => (
              <label key={s} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={targets.includes(s)}
                  onChange={(e) => setTargets(e.target.checked ? [...targets, s] : targets.filter((t) => t !== s))}
                />
                {s.toUpperCase()}
              </label>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <input
              ref={fileInput}
              type="file"
              accept="application/json"
              className="hidden"
              onChange={(e) => e.target.files?.[0] && onFile(e.target.files[0])}
            />
            <button onClick={() => fileInput.current?.click()} className="btn-secondary flex items-center gap-2">
              <FileUp className="w-4 h-4" />
              {snapshot ? t('pages.reconciliation.snapshot', { name: snapshot.name }) : t('pages.reconciliation.importSnapshot')}
            </button>
            {snapshot && (
              <button onClick={() => setSnapshot(null)} className="text-sm text-gray-500 dark:text-gray-400 hover:underline">
                {t('pages.reconciliation.useConnectors')}
              </button>
            )}
            <button
              onClick={() => start.mutate()}
              disabled={targets.length === 0 || start.isPending}
              className="btn-primary flex items-center gap-2"
            >
              <Play className="w-4 h-4" />
              {start.isPending ? t('pages.reconciliation.running') : t('pages.reconciliation.run')}
            </button>
          </div>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {t('pages.reconciliation.liveComparison')}
          </p>
          {snapshotError && <p className="text-sm text-red-600 dark:text-red-400">{snapshotError}</p>}
          {start.isError && <p className="text-sm text-red-600 dark:text-red-400">{errorMessage(start.error)}</p>}
          {start.data?.errors?.length ? (
            <div className="text-sm text-red-600 dark:text-red-400 space-y-1">
              {start.data.errors.map((e) => (
                <p key={e.system}>
                  {e.system.toUpperCase()} : {e.error}
                </p>
              ))}
            </div>
          ) : null}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        {/* Historique */}
        <div className="card lg:col-span-1">
          <h2 className="font-semibold mb-3">{t('pages.reconciliation.runs')}</h2>
          <div className="space-y-2 max-h-[520px] overflow-y-auto">
            {jobs.data?.length === 0 && <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.reconciliation.noRuns')}</p>}
            {jobs.data?.map((job) => (
              <button
                key={job.id}
                onClick={() => setJobId(job.id)}
                className={`w-full text-left p-3 rounded-lg border text-sm ${
                  job.id === currentJob ? 'border-primary-500 bg-primary-50' : 'border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span>{formatLocalDate(job.started_at, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>
                  {job.status === 'completed' ? (
                    <CheckCircle className="w-4 h-4 text-green-500 dark:text-green-400" />
                  ) : job.status === 'failed' ? (
                    <XCircle className="w-4 h-4 text-red-500 dark:text-red-400" />
                  ) : (
                    <RefreshCw className="w-4 h-4 animate-spin text-gray-400" />
                  )}
                </div>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {job.target_systems.join(', ').toUpperCase()} · {job.source === 'snapshot' ? t('pages.reconciliation.snapshotSource') : t('pages.reconciliation.liveSource')}
                </p>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {t('pages.reconciliation.runSummary', { count: job.stats.total ?? 0, user: job.started_by })}
                </p>
              </button>
            ))}
          </div>
        </div>

        {/* Ecarts */}
        <div className="card lg:col-span-3 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
            <h2 className="font-semibold">{t('pages.reconciliation.discrepancies')}</h2>
            <div className="flex gap-2">
              <select value={status} onChange={(e) => setStatus(e.target.value)} className="input w-36">
                <option value="">{t('pages.reconciliation.allStatuses')}</option>
                {Object.entries(STATUS_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
              <select value={severity} onChange={(e) => setSeverity(e.target.value)} className="input w-36">
                <option value="">{t('pages.reconciliation.allSeverities')}</option>
                {(Object.keys(SEVERITY) as Severity[]).map((s) => (
                  <option key={s} value={s}>
                    {SEVERITY[s].label}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-white dark:bg-gray-900">
                <tr className="border-b border-gray-200 dark:border-gray-700 text-left text-gray-500 dark:text-gray-400">
                  <th className="py-2 px-3 font-medium">{t('pages.reconciliation.severity')}</th>
                  <th className="py-2 px-3 font-medium">{t('audit.type')}</th>
                  <th className="py-2 px-3 font-medium">{t('pages.reconciliation.system')}</th>
                  <th className="py-2 px-3 font-medium">{t('audit.account')}</th>
                  <th className="py-2 px-3 font-medium">{t('pages.reconciliation.detail')}</th>
                  <th className="py-2 px-3 font-medium">{t('common.status')}</th>
                </tr>
              </thead>
              <tbody>
                {!currentJob ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-gray-500 dark:text-gray-400">
                      {t('pages.reconciliation.firstComparison')}
                    </td>
                  </tr>
                ) : discrepancies.isLoading ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-gray-500 dark:text-gray-400">
                      {t('pages.reconciliation.loading')}
                    </td>
                  </tr>
                ) : discrepancies.data?.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-gray-500 dark:text-gray-400">
                      {t('pages.reconciliation.noDiscrepancies')}
                    </td>
                  </tr>
                ) : (
                  discrepancies.data?.map((d) => (
                    <tr
                      key={d.id}
                      onClick={() => {
                        setSelected(d)
                        setComment('')
                        resolve.reset()
                      }}
                      className="border-b border-gray-100 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700 cursor-pointer"
                    >
                      <td className="py-2 px-3">
                        <span className={`text-xs px-2 py-0.5 rounded-full ${SEVERITY[d.severity].className}`}>
                          {SEVERITY[d.severity].label}
                        </span>
                      </td>
                      <td className="py-2 px-3">{TYPE_LABELS[d.discrepancy_type] ?? d.discrepancy_type}</td>
                      <td className="py-2 px-3">{d.target_system.toUpperCase()}</td>
                      <td className="py-2 px-3">
                        <code className="bg-gray-100 dark:bg-gray-800 px-1.5 py-0.5 rounded text-xs">{d.account_name}</code>
                      </td>
                      <td className="py-2 px-3 text-gray-500 dark:text-gray-400 max-w-xs truncate">{describe(d)}</td>
                      <td className="py-2 px-3">{STATUS_LABELS[d.status]}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {selected && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setSelected(null)}>
          <div className="bg-white dark:bg-gray-900 rounded-xl shadow-xl max-w-xl w-full m-4 p-6 space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between">
              <div>
                <h2 className="text-lg font-semibold">{TYPE_LABELS[selected.discrepancy_type]}</h2>
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  {selected.target_system.toUpperCase()} · <code>{selected.account_name}</code>
                  {selected.username && selected.username !== selected.account_name && ` · ${selected.username}`}
                </p>
              </div>
              <span className={`text-xs px-2 py-0.5 rounded-full ${SEVERITY[selected.severity].className}`}>
                {SEVERITY[selected.severity].label}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <p className="text-gray-500 dark:text-gray-400 mb-1">{t('pages.reconciliation.reference')}</p>
                <pre className="bg-gray-50 dark:bg-gray-800 rounded p-2 overflow-auto max-h-40">
                  {JSON.stringify(selected.expected, null, 2) ?? '-'}
                </pre>
              </div>
              <div>
                <p className="text-gray-500 dark:text-gray-400 mb-1">{t('pages.reconciliation.system')}</p>
                <pre className="bg-gray-50 dark:bg-gray-800 rounded p-2 overflow-auto max-h-40">
                  {JSON.stringify(selected.actual, null, 2) ?? '-'}
                </pre>
              </div>
            </div>

            {selected.status === 'open' || selected.status === 'failed' ? (
              can('reconcile:run') ? (
                <div className="space-y-3">
                  <p className="text-sm">
                    {selected.source === 'live'
                      ? <>{t('pages.reconciliation.recommendation')}{' '}<strong>{ACTION_LABELS[selected.recommendation]}</strong></>
                      : <strong>{t('pages.reconciliation.readOnly')}</strong>}
                  </p>
                  <textarea
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    placeholder={t('pages.reconciliation.comment')}
                    className="input w-full h-20"
                  />
                  <div className="flex flex-wrap gap-2">
                    {selected.allowed_actions.map((action) => (
                      <button
                        key={action}
                        disabled={resolve.isPending || (action === 'ignore' && !comment.trim())}
                        onClick={() => resolve.mutate({ id: selected.id, action })}
                        className={action === selected.recommendation ? 'btn-primary' : 'btn-secondary'}
                      >
                        {ACTION_LABELS[action]}
                      </button>
                    ))}
                  </div>
                  {resolve.isError && (
                    <p className="text-sm text-red-600 dark:text-red-400 flex items-center gap-1">
                      <AlertTriangle className="w-4 h-4" /> {errorMessage(resolve.error)}
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.reconciliation.readOnly')}</p>
              )
            ) : (
              <p className="text-sm text-gray-600 dark:text-gray-300">
                {STATUS_LABELS[selected.status]}{' '}{t('pages.reconciliation.by')}{' '}{selected.resolved_by}
                {selected.resolved_at && ' ' + t('pages.reconciliation.resolvedAt', { date: formatLocalDate(selected.resolved_at, { dateStyle: 'short', timeStyle: 'short' }) })}
                {selected.resolution && ` (${ACTION_LABELS[selected.resolution]})`}
                {selected.comment && ` : « ${selected.comment} »`}
              </p>
            )}
            <div className="flex justify-end">
              <button onClick={() => setSelected(null)} className="btn-secondary">
                {t('common.close')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
