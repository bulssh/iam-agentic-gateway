/**
 * AuditLogs.tsx - Journal d'audit (lecture seule).
 *
 * Le journal est en ajout seul cote base (triggers) et chaine par empreintes
 * SHA-256 : le bouton « Verifier l'integrite » recalcule la chaine.
 * Chaque entree indique le type d'acteur (humain, agent IA, systeme) et
 * l'identifiant de requete HTTP qui permet de regrouper les evenements lies.
 */
import Modal from '../components/Modal'
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { format } from 'date-fns'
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
  { value: 'AUTH', label: 'Authentification', className: 'bg-slate-100 text-slate-700' },
  { value: 'WORKFLOW', label: 'Circuit', className: 'bg-purple-100 text-purple-700' },
  { value: 'PROVISION', label: 'Provisionnement', className: 'bg-blue-100 text-blue-700' },
  { value: 'RECONCILIATION', label: 'Réconciliation', className: 'bg-teal-100 text-teal-700' },
  { value: 'SYSTEM', label: 'Système', className: 'bg-gray-100 text-gray-700' },
  { value: 'ERROR', label: 'Erreur', className: 'bg-red-100 text-red-700' },
]

const ACTOR_TYPES: Record<ActorType, { label: string; icon: typeof User; className: string }> = {
  human: { label: 'Humain', icon: User, className: 'bg-gray-100 text-gray-700' },
  'ai-agent': { label: 'Agent IA', icon: Bot, className: 'bg-amber-100 text-amber-800' },
  system: { label: 'Système', icon: Cog, className: 'bg-sky-100 text-sky-700' },
}

function SeverityIcon({ severity }: { severity: string }) {
  const level = severity?.toUpperCase()
  if (level === 'ERROR' || level === 'CRITICAL') return <AlertTriangle className="w-4 h-4 text-red-700" />
  if (level === 'WARNING') return <AlertTriangle className="w-4 h-4 text-yellow-500" />
  return <Info className="w-4 h-4 text-blue-500" />
}

function ActorBadge({ entry }: { entry: AuditEntry }) {
  const meta = ACTOR_TYPES[entry.actor_type] ?? ACTOR_TYPES.human
  const Icon = meta.icon
  return (
    <div className="flex flex-col gap-0.5">
      <span className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full w-fit ${meta.className}`}>
        <Icon className="w-3 h-3" />
        {meta.label}
      </span>
      <span className="text-sm text-gray-700">{entry.actor || '-'}</span>
      {entry.on_behalf_of && <span className="text-xs text-gray-600">pour {entry.on_behalf_of}</span>}
    </div>
  )
}

export default function AuditLogs() {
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
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <FileText className="w-8 h-8 text-gray-600" />
            Journal d'audit
          </h1>
          <p className="text-gray-600 mt-1">
            En ajout seul : aucune entrée ne peut être modifiée ni supprimée.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => verify.mutate()} className="btn-secondary flex items-center gap-2" disabled={verify.isPending}>
            <ShieldCheck className="w-4 h-4" />
            {verify.isPending ? 'Vérification…' : "Vérifier l'intégrité"}
          </button>
          <button onClick={() => exportCsv.mutate()} className="btn-secondary flex items-center gap-2" disabled={exportCsv.isPending}
            title="Exporte au format CSV toutes les entrées correspondant aux filtres, avec leurs empreintes">
            <Download className="w-4 h-4" />
            {exportCsv.isPending ? 'Export…' : 'Exporter (CSV)'}
          </button>
          <button onClick={() => (filtering ? search.refetch() : recent.refetch())} className="btn-secondary">
            Rafraîchir
          </button>
        </div>
      </div>

      {verify.data && (
        <div
          className={`card flex items-center gap-3 ${
            verify.data.valid ? 'border-green-200 bg-green-50' : 'border-red-200 bg-red-50'
          }`}
        >
          {verify.data.valid ? (
            <ShieldCheck className="w-5 h-5 text-green-800" />
          ) : (
            <ShieldAlert className="w-5 h-5 text-red-700" />
          )}
          <p className="text-sm">
            {verify.data.valid
              ? `Chaîne intègre : ${verify.data.checked} entrées vérifiées.`
              : `Chaîne rompue à l'entrée n° ${verify.data.broken_at_seq} (après ${verify.data.checked} entrées valides). Le journal a été altéré hors de la gateway.`}
          </p>
        </div>
      )}
      {verify.isError && <div role="alert" className="card text-sm text-red-700">Vérification impossible.</div>}
      {exportCsv.isError && <div role="alert" className="card text-sm text-red-700">Export impossible.</div>}
      {exportCsv.data !== undefined && !exportCsv.isPending && (
        <div role="status" className="card text-sm text-gray-600">Export téléchargé : {exportCsv.data} entrée(s).</div>
      )}

      <div className="card">
        <div className="flex flex-col lg:flex-row gap-4">
          <div className="flex-1 relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-gray-600" />
            <input
              type="text"
              aria-label="Rechercher dans le journal" placeholder="Rechercher (action, compte, acteur, détails)…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="input pl-10"
            />
          </div>
          <div className="flex items-center gap-2">
            <Filter className="w-5 h-5 text-gray-600" />
            <select aria-label="Catégorie" value={category} onChange={(e) => setCategory(e.target.value)} className="input w-44">
              <option value="">Toutes catégories</option>
              {CATEGORIES.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <select
            aria-label="Type d’acteur"
            value={actorType}
            onChange={(e) => setActorType(e.target.value as ActorType | '')}
            className="input w-40"
          >
            <option value="">Tous acteurs</option>
            <option value="human">Humains</option>
            <option value="ai-agent">Agent IA</option>
            <option value="system">Système</option>
          </select>
          <input
            type="text"
            aria-label="ID de requête" placeholder="ID de requête"
            value={requestId}
            onChange={(e) => setRequestId(e.target.value.trim())}
            className="input w-44 font-mono text-xs"
          />
          <select aria-label="Nombre d’entrées affichées" value={limit} onChange={(e) => setLimit(Number(e.target.value))} className="input w-28">
            <option value={50}>50</option>
            <option value={100}>100</option>
            <option value={200}>200</option>
            <option value={500}>500</option>
          </select>
        </div>
        {filtering && search.data && (
          <p className="text-xs text-gray-600 mt-2">{search.data.total} entrée(s) trouvée(s)</p>
        )}
      </div>

      <div className="card overflow-hidden">
        <div className="overflow-x-auto max-h-[600px] overflow-y-auto">
          <table className="w-full">
            <thead className="sticky top-0 bg-white">
              <tr className="border-b border-gray-200 text-left text-sm">
                <th scope="col" className="py-3 px-4 font-medium text-gray-600">Date</th>
                <th scope="col" className="py-3 px-4 font-medium text-gray-600">Catégorie</th>
                <th scope="col" className="py-3 px-4 font-medium text-gray-600">Action</th>
                <th scope="col" className="py-3 px-4 font-medium text-gray-600">Acteur</th>
                <th scope="col" className="py-3 px-4 font-medium text-gray-600">Compte</th>
                <th scope="col" className="py-3 px-4 font-medium text-gray-600">Requête</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="text-center py-8 text-gray-600">
                    Chargement…
                  </td>
                </tr>
              ) : !logs || logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="text-center py-8 text-gray-600">
                    Aucune entrée
                  </td>
                </tr>
              ) : (
                logs.map((log) => {
                  const cat = CATEGORIES.find((c) => c.value === log.event_type)
                  return (
                    <tr
                      key={log.id}
                      onClick={() => setSelected(log)}
                      className="border-b border-gray-100 hover:bg-gray-50 cursor-pointer"
                    >
                      <td className="py-3 px-4 text-sm text-gray-600 whitespace-nowrap">
                        <div className="flex items-center gap-2">
                          <SeverityIcon severity={log.severity} />
                          {log.created_at ? format(new Date(log.created_at), 'dd/MM HH:mm:ss') : '-'}
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <span className={`text-xs px-2 py-1 rounded-full ${cat?.className ?? 'bg-gray-100 text-gray-700'}`}>
                          {cat?.label ?? log.event_type}
                        </span>
                      </td>
                      <td className="py-3 px-4 text-sm max-w-xs truncate">
                        <button type="button" aria-haspopup="dialog" className="text-left hover:underline"
                          aria-label={'Entrée n° ' + log.seq + ' : ' + log.action.replace(/_/g, ' ')}>
                          {log.action.replace(/_/g, ' ')}
                        </button>
                        {log.status && log.status !== 'success' && (
                          <span className="ml-2 text-xs text-gray-600">({log.status})</span>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        <ActorBadge entry={log} />
                      </td>
                      <td className="py-3 px-4 text-sm">
                        {log.account_id && (
                          <code className="bg-gray-100 px-2 py-0.5 rounded text-xs">{log.account_id}</code>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        {log.request_id && (
                          <button
                            onClick={(e) => {
                              e.stopPropagation()
                              setRequestId(log.request_id ?? '')
                            }}
                            title="Afficher les événements de cette requête"
                            className="font-mono text-xs text-blue-600 hover:underline"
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
          <h3 className="font-semibold mb-4">Résultats proches (recherche sémantique)</h3>
          <div className="space-y-2">
            {search.data.semantic_matches.map((match, index) => (
              <div key={index} className="p-3 bg-green-50 rounded-lg text-sm">
                <p>{match.summary}</p>
                <p className="text-xs text-gray-600 mt-1">Score : {(match.score * 100).toFixed(1)} %</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {selected && (
        <Modal titleId="audit-detail-title" onClose={() => setSelected(null)} closeOnBackdrop
          className="w-[calc(100%_-_2rem)] max-w-2xl rounded-xl shadow-xl overflow-y-auto">
          <div className="p-6 space-y-3">
            <div className="flex items-center justify-between">
              <h2 id="audit-detail-title" data-dialog-title tabIndex={-1} className="text-lg font-semibold">Entrée n° {selected.seq}</h2>
              <button onClick={() => setSelected(null)} className="text-gray-600 hover:text-gray-600">
                Fermer
              </button>
            </div>
            <dl className="grid grid-cols-3 gap-2 text-sm">
              <dt className="text-gray-600">Date</dt>
              <dd className="col-span-2">{format(new Date(selected.created_at), 'dd/MM/yyyy HH:mm:ss')}</dd>
              <dt className="text-gray-600">Action</dt>
              <dd className="col-span-2">{selected.action}</dd>
              <dt className="text-gray-600">Acteur</dt>
              <dd className="col-span-2">
                <ActorBadge entry={selected} />
              </dd>
              <dt className="text-gray-600">Adresse IP</dt>
              <dd className="col-span-2">{selected.actor_ip || '-'}</dd>
              <dt className="text-gray-600">ID de requête</dt>
              <dd className="col-span-2 font-mono text-xs">{selected.request_id || '-'}</dd>
              <dt className="text-gray-600">Opération</dt>
              <dd className="col-span-2 font-mono text-xs">{selected.operation_id || '-'}</dd>
              <dt className="text-gray-600">Système cible</dt>
              <dd className="col-span-2">{selected.target_system || '-'}</dd>
            </dl>
            {selected.details && Object.keys(selected.details).length > 0 && (
              <pre className="bg-gray-50 rounded p-3 text-xs overflow-auto max-h-64">
                {JSON.stringify(selected.details, null, 2)}
              </pre>
            )}
          </div>
        </Modal>
      )}
    </div>
  )
}
