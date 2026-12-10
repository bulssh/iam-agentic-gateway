/**
 * AuditLogs.tsx - Journal d'audit (lecture seule).
 *
 * Le journal est en ajout seul cote base (triggers) et chaine par empreintes
 * SHA-256 : le bouton « Verifier l'integrite » recalcule la chaine.
 * Chaque entree indique le type d'acteur (humain, agent IA, systeme) et
 * l'identifiant de requete HTTP qui permet de regrouper les evenements lies.
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { AlertTriangle, Bot, Cog, Download, FileText, Filter, Info, Search, ShieldCheck, ShieldAlert, User } from 'lucide-react'
import {
  ActorType,
  AuditEntry,
  exportAuditLogs,
  getRecentAuditLogs,
  searchAuditLogs,
  verifyAuditChain,
} from '../lib/api'

const CATEGORIES: { value: string; label: string; className: string }[] = [
  { value: 'AUTH', get label() { return i18n.t('pages.auditLogs.authCategory') }, className: 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200' },
  { value: 'WORKFLOW', get label() { return i18n.t('pages.auditLogs.workflowCategory') }, className: 'bg-purple-100 dark:bg-purple-900/40 text-purple-700 dark:text-purple-300' },
  { value: 'PROVISION', get label() { return i18n.t('pages.auditLogs.provisioningCategory') }, className: 'bg-blue-100 dark:bg-blue-900/40 text-blue-700 dark:text-blue-300' },
  { value: 'RECONCILIATION', get label() { return i18n.t('pages.auditLogs.reconciliationCategory') }, className: 'bg-teal-100 dark:bg-teal-900/40 text-teal-700 dark:text-teal-300' },
  { value: 'SYSTEM', get label() { return i18n.t('pages.auditLogs.systemCategory') }, className: 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200' },
  { value: 'ERROR', get label() { return i18n.t('common.error') }, className: 'bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-300' },
]

const ACTOR_TYPES: Record<ActorType, { label: string; icon: typeof User; className: string }> = {
  human: { get label() { return i18n.t('pages.auditLogs.human') }, icon: User, className: 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200' },
  'ai-agent': { get label() { return i18n.t('pages.auditLogs.agent') }, icon: Bot, className: 'bg-amber-100 dark:bg-amber-900/40 text-amber-800 dark:text-amber-300' },
  system: { get label() { return i18n.t('pages.auditLogs.systemCategory') }, icon: Cog, className: 'bg-sky-100 text-sky-700' },
}

function SeverityIcon({ severity }: { severity: string }) {
  const level = severity?.toUpperCase()
  if (level === 'ERROR' || level === 'CRITICAL') return <AlertTriangle className="w-4 h-4 text-red-500 dark:text-red-400" />
  if (level === 'WARNING') return <AlertTriangle className="w-4 h-4 text-yellow-500 dark:text-yellow-400" />
  return <Info className="w-4 h-4 text-blue-500 dark:text-blue-400" />
}

function ActorBadge({ entry }: { entry: AuditEntry }) {
  const { t } = useTranslation()
  const meta = ACTOR_TYPES[entry.actor_type] ?? ACTOR_TYPES.human
  const Icon = meta.icon
  return (
    <div className="flex flex-col gap-0.5">
      <span className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full w-fit ${meta.className}`}>
        <Icon className="w-3 h-3" />
        {meta.label}
      </span>
      <span className="text-sm text-gray-700 dark:text-gray-200">{entry.actor || '-'}</span>
      {entry.on_behalf_of && <span className="text-xs text-gray-400">{t('pages.auditLogs.onBehalfOf')}{' '}{entry.on_behalf_of}</span>}
    </div>
  )
}

export default function AuditLogs() {
  const { t } = useTranslation()
  const [searchQuery, setSearchQuery] = useState('')
  const [category, setCategory] = useState('')
  const [actorType, setActorType] = useState<ActorType | ''>('')
  const [requestId, setRequestId] = useState('')
  const [limit, setLimit] = useState(100)
  const [selected, setSelected] = useState<AuditEntry | null>(null)

  const filtering = !!(searchQuery || category)

  const recent = useQuery({
    queryKey: ['auditLogs', limit, actorType, requestId],
    queryFn: () =>
      getRecentAuditLogs(limit, {
        actor_type: actorType || undefined,
        request_id: requestId || undefined,
      }),
    refetchInterval: 30000,
    enabled: !filtering,
  })

  const search = useQuery({
    queryKey: ['auditSearch', searchQuery, category, actorType, requestId, limit],
    queryFn: () =>
      searchAuditLogs({
        query: searchQuery || undefined,
        event_types: category ? [category] : undefined,
        actor_type: actorType || undefined,
        request_id: requestId || undefined,
        limit,
      }),
    enabled: filtering,
  })

  const verify = useMutation({ mutationFn: verifyAuditChain })
  const exportCsv = useMutation({
    mutationFn: () =>
      exportAuditLogs({
        query: searchQuery || undefined,
        event_types: category ? [category] : undefined,
        actor_type: actorType || undefined,
        request_id: requestId || undefined,
      }),
  })

  const logs = filtering ? search.data?.results : recent.data
  const loading = filtering ? search.isLoading : recent.isLoading

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <FileText className="w-8 h-8 text-gray-400" />
            {t('pages.auditLogs.title')}
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">
            {t('pages.auditLogs.appendOnly')}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => verify.mutate()} className="btn-secondary flex items-center gap-2" disabled={verify.isPending}>
            <ShieldCheck className="w-4 h-4" />
            {verify.isPending ? t('pages.auditLogs.verifying') : t('pages.auditLogs.verify')}
          </button>
          <button onClick={() => exportCsv.mutate()} className="btn-secondary flex items-center gap-2" disabled={exportCsv.isPending}
            title={t('pages.auditLogs.exportHint')}>
            <Download className="w-4 h-4" />
            {exportCsv.isPending ? t('pages.auditLogs.exporting') : t('pages.auditLogs.exportCsv')}
          </button>
          <button onClick={() => (filtering ? search.refetch() : recent.refetch())} className="btn-secondary">
            {t('common.refresh')}
          </button>
        </div>
      </div>

      {verify.data && (
        <div
          className={`card flex items-center gap-3 ${
            verify.data.valid ? 'border-green-200 dark:border-green-700 bg-green-50 dark:bg-green-900/40' : 'border-red-200 dark:border-red-700 bg-red-50 dark:bg-red-900/40'
          }`}
        >
          {verify.data.valid ? (
            <ShieldCheck className="w-5 h-5 text-green-600 dark:text-green-400" />
          ) : (
            <ShieldAlert className="w-5 h-5 text-red-600 dark:text-red-400" />
          )}
          <p className="text-sm">
            {verify.data.valid
              ? t('pages.auditLogs.chainValid', { count: verify.data.checked })
              : t('pages.auditLogs.chainBroken', { sequence: verify.data.broken_at_seq, count: verify.data.checked })}
          </p>
        </div>
      )}
      {verify.isError && <div className="card text-sm text-red-600 dark:text-red-400">{t('pages.auditLogs.verifyFailed')}</div>}
      {exportCsv.isError && <div className="card text-sm text-red-600 dark:text-red-400">{t('pages.auditLogs.exportFailed')}</div>}
      {exportCsv.data !== undefined && !exportCsv.isPending && (
        <div className="card text-sm text-gray-600 dark:text-gray-300">{t('pages.auditLogs.exported', { count: exportCsv.data })}</div>
      )}

      <div className="card">
        <div className="flex flex-col lg:flex-row gap-4">
          <div className="flex-1 relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-gray-400" />
            <input
              type="text"
              placeholder={t('pages.auditLogs.search')}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="input pl-10"
            />
          </div>
          <div className="flex items-center gap-2">
            <Filter className="w-5 h-5 text-gray-400" />
            <select value={category} onChange={(e) => setCategory(e.target.value)} className="input w-44">
              <option value="">{t('pages.auditLogs.categories')}</option>
              {CATEGORIES.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <select
            value={actorType}
            onChange={(e) => setActorType(e.target.value as ActorType | '')}
            className="input w-40"
          >
            <option value="">{t('pages.auditLogs.actors')}</option>
            <option value="human">{t('pages.auditLogs.humans')}</option>
            <option value="ai-agent">{t('pages.auditLogs.agent')}</option>
            <option value="system">{t('pages.auditLogs.systemCategory')}</option>
          </select>
          <input
            type="text"
            placeholder={t('pages.auditLogs.requestId')}
            value={requestId}
            onChange={(e) => setRequestId(e.target.value.trim())}
            className="input w-44 font-mono text-xs"
          />
          <select value={limit} onChange={(e) => setLimit(Number(e.target.value))} className="input w-28">
            <option value={50}>50</option>
            <option value={100}>100</option>
            <option value={200}>200</option>
            <option value={500}>500</option>
          </select>
        </div>
        {filtering && search.data && (
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-2">{t('pages.auditLogs.matches', { count: search.data.total })}</p>
        )}
      </div>

      <div className="card overflow-hidden">
        <div className="overflow-x-auto max-h-[600px] overflow-y-auto">
          <table className="w-full">
            <thead className="sticky top-0 bg-white dark:bg-gray-900">
              <tr className="border-b border-gray-200 dark:border-gray-700 text-left text-sm">
                <th className="py-3 px-4 font-medium text-gray-500 dark:text-gray-400">{t('workflows.date')}</th>
                <th className="py-3 px-4 font-medium text-gray-500 dark:text-gray-400">{t('pages.auditLogs.category')}</th>
                <th className="py-3 px-4 font-medium text-gray-500 dark:text-gray-400">{t('audit.action')}</th>
                <th className="py-3 px-4 font-medium text-gray-500 dark:text-gray-400">{t('audit.actor')}</th>
                <th className="py-3 px-4 font-medium text-gray-500 dark:text-gray-400">{t('audit.account')}</th>
                <th className="py-3 px-4 font-medium text-gray-500 dark:text-gray-400">{t('pages.auditLogs.request')}</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="text-center py-8 text-gray-500 dark:text-gray-400">
                    {t('pages.auditLogs.loading')}
                  </td>
                </tr>
              ) : !logs || logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="text-center py-8 text-gray-500 dark:text-gray-400">
                    {t('pages.auditLogs.empty')}
                  </td>
                </tr>
              ) : (
                logs.map((log) => {
                  const cat = CATEGORIES.find((c) => c.value === log.event_type)
                  return (
                    <tr
                      key={log.id}
                      onClick={() => setSelected(log)}
                      className="border-b border-gray-100 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-700 cursor-pointer"
                    >
                      <td className="py-3 px-4 text-sm text-gray-500 dark:text-gray-400 whitespace-nowrap">
                        <div className="flex items-center gap-2">
                          <SeverityIcon severity={log.severity} />
                          {log.created_at ? formatLocalDate(log.created_at, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '-'}
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <span className={`text-xs px-2 py-1 rounded-full ${cat?.className ?? 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200'}`}>
                          {cat?.label ?? log.event_type}
                        </span>
                      </td>
                      <td className="py-3 px-4 text-sm max-w-xs truncate">
                        {log.action.replace(/_/g, ' ')}
                        {log.status && log.status !== 'success' && (
                          <span className="ml-2 text-xs text-gray-400">({log.status})</span>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        <ActorBadge entry={log} />
                      </td>
                      <td className="py-3 px-4 text-sm">
                        {log.account_id && (
                          <code className="bg-gray-100 dark:bg-gray-800 px-2 py-0.5 rounded text-xs">{log.account_id}</code>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        {log.request_id && (
                          <button
                            onClick={(e) => {
                              e.stopPropagation()
                              setRequestId(log.request_id ?? '')
                            }}
                            title={t('pages.auditLogs.traceRequest')}
                            className="font-mono text-xs text-blue-600 dark:text-blue-400 hover:underline"
                          >
                            {log.request_id.slice(0, 8)}
                          </button>
                        )}
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {filtering && searchQuery && search.data?.semantic_matches && search.data.semantic_matches.length > 0 && (
        <div className="card">
          <h3 className="font-semibold mb-4">{t('pages.auditLogs.semantic')}</h3>
          <div className="space-y-2">
            {search.data.semantic_matches.map((match, index) => (
              <div key={index} className="p-3 bg-green-50 dark:bg-green-900/40 rounded-lg text-sm">
                <p>{match.summary}</p>
                <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">{t('pages.auditLogs.score')}{' '}{(match.score * 100).toFixed(1)} %</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {selected && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setSelected(null)}>
          <div className="bg-white dark:bg-gray-900 rounded-xl shadow-xl max-w-2xl w-full m-4 p-6 space-y-3" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold">{t('pages.auditLogs.entry')}{' '}{selected.seq}</h2>
              <button onClick={() => setSelected(null)} className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200">
                {t('common.close')}
              </button>
            </div>
            <dl className="grid grid-cols-3 gap-2 text-sm">
              <dt className="text-gray-500 dark:text-gray-400">{t('workflows.date')}</dt>
              <dd className="col-span-2">{formatLocalDate(selected.created_at)}</dd>
              <dt className="text-gray-500 dark:text-gray-400">{t('audit.action')}</dt>
              <dd className="col-span-2">{selected.action}</dd>
              <dt className="text-gray-500 dark:text-gray-400">{t('audit.actor')}</dt>
              <dd className="col-span-2">
                <ActorBadge entry={selected} />
              </dd>
              <dt className="text-gray-500 dark:text-gray-400">{t('pages.auditLogs.ipAddress')}</dt>
              <dd className="col-span-2">{selected.actor_ip || '-'}</dd>
              <dt className="text-gray-500 dark:text-gray-400">{t('pages.auditLogs.requestId')}</dt>
              <dd className="col-span-2 font-mono text-xs">{selected.request_id || '-'}</dd>
              <dt className="text-gray-500 dark:text-gray-400">{t('workflows.operation')}</dt>
              <dd className="col-span-2 font-mono text-xs">{selected.operation_id || '-'}</dd>
              <dt className="text-gray-500 dark:text-gray-400">{t('pages.auditLogs.target')}</dt>
              <dd className="col-span-2">{selected.target_system || '-'}</dd>
            </dl>
            {selected.details && Object.keys(selected.details).length > 0 && (
              <pre className="bg-gray-50 dark:bg-gray-800 rounded p-3 text-xs overflow-auto max-h-64">
                {JSON.stringify(selected.details, null, 2)}
              </pre>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
