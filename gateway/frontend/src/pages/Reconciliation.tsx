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
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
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
  critical: { label: 'Critique', className: 'bg-red-600 text-white' },
  high: { label: 'Élevée', className: 'bg-orange-100 dark:bg-orange-900/40 text-orange-800 dark:text-orange-300' },
  medium: { label: 'Moyenne', className: 'bg-yellow-100 dark:bg-yellow-900/40 text-yellow-800 dark:text-yellow-300' },
  low: { label: 'Faible', className: 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200' },
}

const TYPE_LABELS: Record<string, string> = {
  leaver_still_active: 'Départ encore actif',
  orphan_account: 'Compte orphelin',
  disabled_still_active: 'Identité désactivée, compte actif',
  excess_entitlement: 'Droit en trop',
  missing_account: 'Compte manquant',
  missing_entitlement: 'Droit manquant',
  attribute_mismatch: 'Attribut différent',
}

const ACTION_LABELS: Record<ResolutionAction, string> = {
  create: 'Créer le compte',
  import: 'Importer dans la référence',
  disable: 'Désactiver le compte',
  delete: 'Supprimer le compte',
  revoke: 'Retirer le droit',
  grant: 'Accorder le droit',
  update: 'Corriger l’attribut',
  ignore: 'Ignorer',
}

const STATUS_LABELS: Record<Discrepancy['status'], string> = {
  open: 'Ouvert',
  resolved: 'Résolu',
  ignored: 'Ignoré',
  failed: 'Échec',
}

function describe(d: Discrepancy): string {
  const exp = d.expected ?? {}
  const act = d.actual ?? {}
  switch (d.discrepancy_type) {
    case 'excess_entitlement':
      return `Présent dans le système : ${act.entitlement}`
    case 'missing_entitlement':
      return `Attendu : ${exp.entitlement}`
    case 'attribute_mismatch':
      return `Mail attendu ${exp.email}, trouvé ${act.email}`
    case 'leaver_still_active':
    case 'disabled_still_active':
      return `Identité ${exp.status}, compte actif`
    case 'orphan_account':
      return Array.isArray(act.entitlements) && act.entitlements.length
        ? `Droits : ${(act.entitlements as string[]).join(', ')}`
        : 'Aucune identité dans la référence'
    case 'missing_account':
      return Array.isArray(exp.entitlements) ? `Droits attendus : ${(exp.entitlements as string[]).join(', ')}` : ''
    default:
      return ''
  }
}

export default function Reconciliation() {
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
      if (Object.keys(data).length === 0) throw new Error('aucun système trouvé')
      setSnapshot({ name: file.name, data })
      setTargets(Object.keys(data).filter((k) => SYSTEMS.includes(k)))
    } catch (e) {
      setSnapshot(null)
      setSnapshotError(`Instantané illisible : ${(e as Error).message}`)
    }
  }

  const errorMessage = (err: unknown) =>
    (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? 'Action impossible'

  const openBySeverity = summary.data?.open_by_severity ?? {}

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <Scale className="w-8 h-8 text-gray-400" />
            Réconciliation
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">La référence des identités comparée aux comptes réels des systèmes.</p>
        </div>
        <button onClick={refresh} className="btn-secondary flex items-center gap-2">
          <RefreshCw className="w-4 h-4" /> Rafraîchir
        </button>
      </div>

      {/* Ecarts ouverts par gravite */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
        <div className="card">
          <p className="text-sm text-gray-500 dark:text-gray-400">Écarts ouverts</p>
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
          <h2 className="font-semibold">Nouvelle comparaison</h2>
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
              {snapshot ? `Instantané : ${snapshot.name}` : 'Importer un instantané (optionnel)'}
            </button>
            {snapshot && (
              <button onClick={() => setSnapshot(null)} className="text-sm text-gray-500 dark:text-gray-400 hover:underline">
                Revenir aux connecteurs
              </button>
            )}
            <button
              onClick={() => start.mutate()}
              disabled={targets.length === 0 || start.isPending}
              className="btn-primary flex items-center gap-2"
            >
              <Play className="w-4 h-4" />
              {start.isPending ? 'Comparaison…' : 'Lancer'}
            </button>
          </div>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Sans instantané, les connecteurs des systèmes sont interrogés en direct.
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
          <h2 className="font-semibold mb-3">Exécutions</h2>
          <div className="space-y-2 max-h-[520px] overflow-y-auto">
            {jobs.data?.length === 0 && <p className="text-sm text-gray-500 dark:text-gray-400">Aucune exécution</p>}
            {jobs.data?.map((job) => (
              <button
                key={job.id}
                onClick={() => setJobId(job.id)}
                className={`w-full text-left p-3 rounded-lg border text-sm ${
                  job.id === currentJob ? 'border-primary-500 bg-primary-50' : 'border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span>{format(new Date(job.started_at), 'dd/MM HH:mm')}</span>
                  {job.status === 'completed' ? (
                    <CheckCircle className="w-4 h-4 text-green-500 dark:text-green-400" />
                  ) : job.status === 'failed' ? (
                    <XCircle className="w-4 h-4 text-red-500 dark:text-red-400" />
                  ) : (
                    <RefreshCw className="w-4 h-4 animate-spin text-gray-400" />
                  )}
                </div>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {job.target_systems.join(', ').toUpperCase()} · {job.source === 'snapshot' ? 'instantané' : 'direct'}
                </p>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {job.stats.total ?? 0} écart(s) · {job.started_by}
                </p>
              </button>
            ))}
          </div>
        </div>

        {/* Ecarts */}
        <div className="card lg:col-span-3 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
            <h2 className="font-semibold">Écarts</h2>
            <div className="flex gap-2">
              <select value={status} onChange={(e) => setStatus(e.target.value)} className="input w-36">
                <option value="">Tous statuts</option>
                {Object.entries(STATUS_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
              <select value={severity} onChange={(e) => setSeverity(e.target.value)} className="input w-36">
                <option value="">Toutes gravités</option>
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
                  <th className="py-2 px-3 font-medium">Gravité</th>
                  <th className="py-2 px-3 font-medium">Type</th>
                  <th className="py-2 px-3 font-medium">Système</th>
                  <th className="py-2 px-3 font-medium">Compte</th>
                  <th className="py-2 px-3 font-medium">Détail</th>
                  <th className="py-2 px-3 font-medium">Statut</th>
                </tr>
              </thead>
              <tbody>
                {!currentJob ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-gray-500 dark:text-gray-400">
                      Lancez une première comparaison.
                    </td>
                  </tr>
                ) : discrepancies.isLoading ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-gray-500 dark:text-gray-400">
                      Chargement…
                    </td>
                  </tr>
                ) : discrepancies.data?.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-gray-500 dark:text-gray-400">
                      Aucun écart pour ces filtres.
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
                <p className="text-gray-500 dark:text-gray-400 mb-1">Référence</p>
                <pre className="bg-gray-50 dark:bg-gray-800 rounded p-2 overflow-auto max-h-40">
                  {JSON.stringify(selected.expected, null, 2) ?? '-'}
                </pre>
              </div>
              <div>
                <p className="text-gray-500 dark:text-gray-400 mb-1">Système</p>
                <pre className="bg-gray-50 dark:bg-gray-800 rounded p-2 overflow-auto max-h-40">
                  {JSON.stringify(selected.actual, null, 2) ?? '-'}
                </pre>
              </div>
            </div>

            {selected.status === 'open' || selected.status === 'failed' ? (
              can('reconcile:run') ? (
                <div className="space-y-3">
                  <p className="text-sm">
                    Recommandation : <strong>{ACTION_LABELS[selected.recommendation]}</strong>
                  </p>
                  <textarea
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    placeholder="Commentaire (obligatoire pour ignorer)"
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
                <p className="text-sm text-gray-500 dark:text-gray-400">Lecture seule.</p>
              )
            ) : (
              <p className="text-sm text-gray-600 dark:text-gray-300">
                {STATUS_LABELS[selected.status]} par {selected.resolved_by}
                {selected.resolved_at && ` le ${format(new Date(selected.resolved_at), 'dd/MM/yyyy HH:mm')}`}
                {selected.resolution && ` (${ACTION_LABELS[selected.resolution]})`}
                {selected.comment && ` : « ${selected.comment} »`}
              </p>
            )}
            <div className="flex justify-end">
              <button onClick={() => setSelected(null)} className="btn-secondary">
                Fermer
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
