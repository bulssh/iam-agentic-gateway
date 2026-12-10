/**
 * Monitoring.tsx - Surveillance des acces existants (IA niveau 2, CU6).
 *
 * Chaque nuit (ou a la demande), les regles relevent les comptes dormants, les
 * conflits de separation des taches, les droits gardes d'un ancien poste, les
 * departs encore porteurs de droits, les anomalies du journal et les ecarts de
 * reconciliation. L'agent IA les classe et les explique. Il ne corrige rien :
 * une action proposee n'est lancee que par un humain, sous forme de demande
 * soumise au circuit d'approbation habituel.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, Eye, Play, RefreshCw, ShieldAlert } from 'lucide-react'
import {
  Finding,
  FindingStatus,
  Severity,
  AgentRunResult,
  dismissFinding,
  investigateFinding,
  getFindings,
  getMonitoringRuns,
  openFindingRequest,
  runMonitoring,
} from '../lib/api'
import { useAuthStore } from '../store/auth'
import { RunView } from './Copilot'

const SEVERITY: Record<Severity, { label: string; className: string }> = {
  critical: { label: 'Critique', className: 'bg-red-600 text-white' },
  high: { label: 'Élevée', className: 'bg-orange-100 dark:bg-orange-900/40 text-orange-800 dark:text-orange-300' },
  medium: { label: 'Moyenne', className: 'bg-yellow-100 dark:bg-yellow-900/40 text-yellow-800 dark:text-yellow-300' },
  low: { label: 'Faible', className: 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200' },
}

const STATUS_LABELS: Record<FindingStatus | 'all', string> = {
  open: 'À traiter',
  action_opened: 'Demande ouverte',
  dismissed: 'Écartés',
  resolved: 'Résolus',
  all: 'Tous',
}

const errorMessage = (err: any) => err?.response?.data?.detail || 'Erreur inattendue'
const formatDate = (value: string | null | undefined) => (value ? new Date(value).toLocaleString('fr-FR') : '-')

function FindingRow({ finding, canAct }: { finding: Finding; canAct: boolean }) {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [comment, setComment] = useState('')
  const [choice, setChoice] = useState<string>(finding.proposed_action?.request?.roles_to_remove?.[0] || '')
  const [error, setError] = useState('')
  const [created, setCreated] = useState<string | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['findings'] })
  const launch = useMutation({
    mutationFn: () => openFindingRequest(finding.id, finding.proposed_action?.choices ? [choice] : undefined),
    onSuccess: (r) => { setCreated(r.request.id); refresh() },
    onError: (e) => setError(errorMessage(e)),
  })
  const dismiss = useMutation({
    mutationFn: () => dismissFinding(finding.id, comment),
    onSuccess: refresh,
    onError: (e) => setError(errorMessage(e)),
  })
  const [investigation, setInvestigation] = useState<AgentRunResult | null>(null)
  const investigate = useMutation({
    mutationFn: () => investigateFinding(finding.id),
    onSuccess: (r) => { setInvestigation(r); setError('') },
    onError: (e) => setError(errorMessage(e)),
  })
  const action = finding.proposed_action
  const sev = SEVERITY[finding.severity]

  return (
    <div className="p-4 space-y-2">
      <button className="w-full text-left flex items-start gap-3" onClick={() => setOpen(!open)}>
        <span className="w-10 text-right font-mono text-sm text-gray-500 dark:text-gray-400 pt-0.5">{finding.priority}</span>
        <span className={`px-2 py-0.5 rounded text-xs font-medium whitespace-nowrap ${sev.className}`}>{sev.label}</span>
        <div className="flex-1">
          <div className="text-xs text-gray-500 dark:text-gray-400">{finding.kind_label}</div>
          <div className="font-medium">{finding.summary}</div>
        </div>
        {finding.status !== 'open' && <span className="text-xs text-gray-500 dark:text-gray-400">{STATUS_LABELS[finding.status]}</span>}
      </button>
      {open && (
        <div className="ml-14 space-y-3 text-sm">
          {finding.explanation && <p className="text-gray-700 dark:text-gray-200 flex gap-2"><Bot className="w-4 h-4 text-blue-500 dark:text-blue-400 shrink-0 mt-0.5" />{finding.explanation}</p>}
          <p className="text-xs text-gray-400">
            Priorité {finding.priority} (règles : {finding.rule_priority}). Détecté le {formatDate(finding.detected_at)},
            vu pour la dernière fois le {formatDate(finding.last_seen_at)}.
          </p>
          {finding.status === 'dismissed' && <p className="text-gray-600 dark:text-gray-300">Écarté par {finding.decided_by} : {finding.comment}</p>}
          {finding.operation_id && (
            <p>Demande ouverte par {finding.decided_by} : <Link className="text-blue-600 dark:text-blue-400 hover:underline" to="/dashboard/workflows">voir les demandes</Link></p>
          )}
          {investigation && <RunView run={investigation} />}
          {created && <p className="text-green-700 dark:text-green-300">Demande créée : elle attend maintenant son circuit d'approbation.</p>}
          {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-2 rounded">{error}</div>}
          {finding.status === 'open' && action && (
            <div className="border rounded p-3 space-y-2 bg-gray-50 dark:bg-gray-800">
              <div className="font-medium">Proposition : {action.label}</div>
              {action.type === 'open_request' && canAct && (
                <div className="flex flex-wrap items-center gap-2">
                  {action.choices && action.choices.length > 0 && (
                    <select className="input w-auto" value={choice} onChange={(e) => setChoice(e.target.value)}>
                      {action.choices.map((c) => <option key={c} value={c}>Retirer {c}</option>)}
                    </select>
                  )}
                  <button className="btn-primary text-sm" disabled={launch.isPending} onClick={() => launch.mutate()}>
                    Ouvrir la demande
                  </button>
                  <span className="text-xs text-gray-500 dark:text-gray-400">Rien n'est modifié avant l'approbation.</span>
                </div>
              )}
              {action.type === 'reconcile' && (
                <Link className="text-blue-600 dark:text-blue-400 hover:underline" to="/dashboard/reconciliation">Aller à la réconciliation</Link>
              )}
              {canAct && !investigation && (
                <button className="btn-secondary text-sm flex items-center gap-1" disabled={investigate.isPending}
                  onClick={() => investigate.mutate()}>
                  <Bot className="w-4 h-4" /> {investigate.isPending ? "L'agent enquête..." : "Demander une enquête à l'agent"}
                </button>
              )}
              {canAct && (
                <div className="flex gap-2 pt-1">
                  <input className="input flex-1" placeholder="Raison pour écarter ce constat" value={comment}
                    onChange={(e) => setComment(e.target.value)} />
                  <button className="btn-secondary text-sm" disabled={comment.trim().length < 3 || dismiss.isPending}
                    onClick={() => dismiss.mutate()}>Écarter</button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function Monitoring() {
  const queryClient = useQueryClient()
  const can = useAuthStore((s) => s.can)
  const [status, setStatus] = useState<FindingStatus | 'all'>('open')
  const [error, setError] = useState('')
  const runs = useQuery({ queryKey: ['monitoringRuns'], queryFn: getMonitoringRuns })
  const findings = useQuery({ queryKey: ['findings', status], queryFn: () => getFindings(status) })
  const start = useMutation({
    mutationFn: runMonitoring,
    onSuccess: () => {
      setError('')
      queryClient.invalidateQueries({ queryKey: ['monitoringRuns'] })
      queryClient.invalidateQueries({ queryKey: ['findings'] })
    },
    onError: (e) => setError(errorMessage(e)),
  })
  const last = runs.data?.[0]
  const canAct = can('reconcile:run')

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <ShieldAlert className="w-7 h-7 text-blue-500 dark:text-blue-400" /> Surveillance
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">Rapport de nuit de l'agent IA sur les accès existants. Il propose, un humain décide.</p>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary flex items-center gap-2" onClick={() => queryClient.invalidateQueries()}>
            <RefreshCw className="w-4 h-4" /> Actualiser
          </button>
          {canAct && (
            <button className="btn-primary flex items-center gap-2" disabled={start.isPending} onClick={() => start.mutate()}>
              <Play className="w-4 h-4" /> {start.isPending ? 'Analyse...' : 'Lancer maintenant'}
            </button>
          )}
        </div>
      </div>

      {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-3 rounded text-sm">{error}</div>}

      {last ? (
        <div className="card space-y-3">
          <div className="flex flex-wrap justify-between gap-2 text-sm text-gray-500 dark:text-gray-400">
            <span>Dernier rapport : {formatDate(last.finished_at || last.started_at)} ({last.triggered_by === 'scheduler' ? 'nuit' : `lancé par ${last.triggered_by}`})</span>
            <span>
              {last.conclusion.degraded ? 'Mode dégradé : priorités des règles' : `Modèle ${last.conclusion.model || '-'}`}
              {last.conclusion.new !== undefined && `, ${last.conclusion.new} nouveau(x), ${last.conclusion.auto_resolved ?? 0} résolu(s) depuis`}
            </span>
          </div>
          {last.conclusion.summary && <p className="flex gap-2"><Bot className="w-5 h-5 text-blue-500 dark:text-blue-400 shrink-0" />{last.conclusion.summary}</p>}
          {last.conclusion.by_severity && (
            <div className="flex flex-wrap gap-2">
              {(Object.keys(SEVERITY) as Severity[]).map((s) => (
                <span key={s} className={`px-2 py-1 rounded text-xs font-medium ${SEVERITY[s].className}`}>
                  {SEVERITY[s].label} : {last.conclusion.by_severity?.[s] ?? 0}
                </span>
              ))}
            </div>
          )}
          {last.status === 'failed' && <p className="text-red-600 dark:text-red-400 text-sm">Échec : {last.conclusion.error}</p>}
        </div>
      ) : (
        <div className="card text-gray-500 dark:text-gray-400 text-sm flex items-center gap-2"><Eye className="w-4 h-4" /> Aucun rapport pour l'instant.</div>
      )}

      <div className="flex gap-2 border-b">
        {(Object.keys(STATUS_LABELS) as (FindingStatus | 'all')[]).map((s) => (
          <button key={s} onClick={() => setStatus(s)}
            className={`px-4 py-2 -mb-px border-b-2 text-sm ${status === s ? 'border-blue-600 text-blue-700 dark:text-blue-300 font-medium' : 'border-transparent text-gray-500 dark:text-gray-400'}`}>
            {STATUS_LABELS[s]}
          </button>
        ))}
      </div>

      <div className="card p-0 divide-y">
        {(findings.data || []).length === 0 && <p className="p-6 text-gray-500 dark:text-gray-400 text-sm">Aucun constat.</p>}
        {(findings.data || []).map((f) => <FindingRow key={f.id} finding={f} canAct={canAct} />)}
      </div>
    </div>
  )
}
