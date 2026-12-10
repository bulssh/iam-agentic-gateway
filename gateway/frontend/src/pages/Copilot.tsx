/**
 * Copilot.tsx - Le copilote IAM (IA niveau 3, CDC 9.6).
 *
 * Une demande en langage naturel (« Marie Durand arrive lundi en compta, meme acces
 * que Laura ») : l'agent enquete avec ses outils en lecture, puis presente un plan.
 * L'humain valide, retire des actions ou refuse. Seule la validation ouvre des
 * demandes, qui suivent ensuite le circuit d'approbation habituel. Le copilote
 * propose aussi de lui-meme de traiter les constats de la surveillance de nuit.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Bot, CheckCircle, Lightbulb, Send, Wrench, XCircle } from 'lucide-react'
import {
  AgentRunResult,
  PlanAction,
  RiskLevel,
  askCopilot,
  getAgentRuns,
  getAgentSuggestions,
  planFromSuggestion,
  rejectPlan,
  validatePlan,
} from '../lib/api'
import { useAuthStore } from '../store/auth'

const TYPE_LABELS: Record<string, string> = {
  joiner: 'Arrivée', mover: 'Mutation', leaver: 'Départ', access: "Demande d'accès",
}
const RISK: Record<RiskLevel, string> = {
  low: 'bg-green-100 dark:bg-green-900/40 text-green-800 dark:text-green-300', medium: 'bg-yellow-100 dark:bg-yellow-900/40 text-yellow-800 dark:text-yellow-300',
  high: 'bg-orange-100 dark:bg-orange-900/40 text-orange-800 dark:text-orange-300', critical: 'bg-red-100 dark:bg-red-900/40 text-red-800 dark:text-red-300',
}
const RECO: Record<string, string> = {
  approve: 'Rien de bloquant relevé', review: 'Examen attentif conseillé', reject: 'Refus conseillé', none: 'Aucune action nécessaire',
}
const PLAN_STATUS: Record<string, string> = {
  proposed: 'À valider', validated: 'Validé : demandes ouvertes', modified: 'Modifié puis validé : demandes ouvertes', rejected: 'Refusé',
}
const errorMessage = (err: any) => err?.response?.data?.detail || 'Erreur inattendue'

function describe(action: PlanAction): string {
  const who = action.account_id || `${action.first_name || ''} ${action.last_name || ''}`.trim()
  const parts = [`${TYPE_LABELS[action.request_type]} : ${who}`]
  if (action.department) parts.push(`service ${action.department}`)
  if (action.job_title) parts.push(action.job_title)
  if (action.roles?.length) parts.push(`rôles ${action.roles.join(', ')}`)
  if (action.roles_to_remove?.length) parts.push(`retirer ${action.roles_to_remove.join(', ')}`)
  if (action.start_date) parts.push(`le ${action.start_date}`)
  return parts.join(' · ')
}

export function RunView({ run }: { run: AgentRunResult }) {
  const queryClient = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const [removed, setRemoved] = useState<number[]>([])
  const [error, setError] = useState('')
  const [current, setCurrent] = useState(run)
  const plan = current.plan
  const done = (r: AgentRunResult) => { setCurrent(r); setError(''); queryClient.invalidateQueries({ queryKey: ['agentRuns'] }) }
  const validate = useMutation({
    mutationFn: () => validatePlan(plan!.id, removed.length ? plan!.actions.filter((_, i) => !removed.includes(i)) : undefined),
    onSuccess: done, onError: (e) => setError(errorMessage(e)),
  })
  const reject = useMutation({ mutationFn: () => rejectPlan(plan!.id), onSuccess: done, onError: (e) => setError(errorMessage(e)) })
  const c = current.conclusion
  const mine = current.user === user?.username || user?.roles?.includes('admin')

  return (
    <div className="card space-y-3">
      <div className="text-sm text-gray-500 dark:text-gray-400">{current.kind === 'investigation' ? 'Enquête' : 'Demande'} de {current.user} : « {current.goal} »</div>
      <div className="flex gap-2">
        <Bot className="w-5 h-5 text-blue-500 dark:text-blue-400 shrink-0 mt-0.5" />
        <div className="space-y-2">
          <p className="whitespace-pre-line">{c.summary}</p>
          <div className="flex flex-wrap gap-2 text-xs">
            {c.risk_score !== null && c.risk_score !== undefined && <span className="px-2 py-0.5 rounded bg-gray-100 dark:bg-gray-800">Risque {c.risk_score}</span>}
            {c.recommendation && <span className="px-2 py-0.5 rounded bg-gray-100 dark:bg-gray-800">{RECO[c.recommendation]}</span>}
            {current.status === 'degraded' && <span className="badge-warning">Mode dégradé</span>}
          </div>
          {!!c.attention_points?.length && (
            <ul className="text-sm text-orange-800 dark:text-orange-300 space-y-1">
              {c.attention_points.map((a, i) => <li key={i} className="flex gap-1"><AlertTriangle className="w-4 h-4 shrink-0" />{a}</li>)}
            </ul>
          )}
        </div>
      </div>

      {current.steps.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-gray-600 dark:text-gray-300 flex items-center gap-1"><Wrench className="w-4 h-4" /> {current.steps.length} étape(s) d'enquête</summary>
          <ol className="mt-2 space-y-1">
            {current.steps.map((s) => (
              <li key={s.id} className={s.status === 'ok' ? '' : 'text-red-700 dark:text-red-300'}>
                <span className="font-mono">{s.id}</span> {s.tool}({Object.values(s.arguments || {}).filter(Boolean).join(', ')})
                {s.status !== 'ok' && ` : ${typeof s.result === 'string' ? s.result : s.status}`}
                {s.suspicious && ' (texte suspect signalé)'}
                {c.facts_cited?.includes(s.id) && <span className="text-blue-600 dark:text-blue-400"> (cité)</span>}
              </li>
            ))}
          </ol>
        </details>
      )}

      {plan && (
        <div className="border rounded p-3 space-y-2">
          <div className="flex justify-between items-center">
            <h3 className="font-semibold">Plan d'action</h3>
            <span className="text-xs text-gray-500 dark:text-gray-400">{PLAN_STATUS[plan.status]}{plan.decided_by && ` par ${plan.decided_by}`}</span>
          </div>
          <ul className="space-y-2">
            {plan.actions.map((a, i) => (
              <li key={i} className={`text-sm flex items-start gap-2 ${removed.includes(i) ? 'line-through text-gray-400' : ''}`}>
                {plan.status === 'proposed' && mine && (
                  <input type="checkbox" className="mt-1" checked={!removed.includes(i)}
                    onChange={() => setRemoved(removed.includes(i) ? removed.filter((x) => x !== i) : [...removed, i])} />
                )}
                <div className="flex-1">
                  <div className="font-medium">{describe(a)}</div>
                  <div className="text-gray-500 dark:text-gray-400">{a.reason}</div>
                  {a.risk?.level && (
                    <span className={`inline-block mt-1 px-2 py-0.5 rounded text-xs ${RISK[a.risk.level]}`}>
                      Risque {a.risk.score}{a.risk.sod_conflicts?.length ? ` · conflit SoD : ${a.risk.sod_conflicts.join(', ')}` : ''}
                    </span>
                  )}
                  {a.operation_id && <div><Link className="text-blue-600 dark:text-blue-400 hover:underline text-xs" to="/dashboard/workflows">Demande ouverte, voir le circuit</Link></div>}
                </div>
              </li>
            ))}
          </ul>
          {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-2 rounded text-sm">{error}</div>}
          {plan.status === 'proposed' && mine && (
            <div className="flex gap-2 justify-end items-center">
              <span className="text-xs text-gray-500 dark:text-gray-400 mr-auto">Valider ouvre les demandes ; elles passent ensuite par le circuit d'approbation.</span>
              <button className="btn-secondary flex items-center gap-1" disabled={reject.isPending} onClick={() => reject.mutate()}>
                <XCircle className="w-4 h-4" /> Refuser
              </button>
              <button className="btn-primary flex items-center gap-1" disabled={validate.isPending || removed.length === plan.actions.length}
                onClick={() => validate.mutate()}>
                <CheckCircle className="w-4 h-4" /> {removed.length ? 'Valider les actions cochées' : 'Valider'}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function Copilot() {
  const can = useAuthStore((s) => s.can)
  const queryClient = useQueryClient()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [latest, setLatest] = useState<AgentRunResult | null>(null)
  const runs = useQuery({ queryKey: ['agentRuns'], queryFn: getAgentRuns })
  const suggestions = useQuery({ queryKey: ['agentSuggestions'], queryFn: getAgentSuggestions, enabled: can('reconcile:read') })
  const ask = useMutation({
    mutationFn: () => askCopilot(message),
    onSuccess: (r) => { setLatest(r); setMessage(''); setError(''); queryClient.invalidateQueries({ queryKey: ['agentRuns'] }) },
    onError: (e) => setError(errorMessage(e)),
  })
  const fromSuggestion = useMutation({
    mutationFn: (ids: string[]) => planFromSuggestion(ids),
    onSuccess: (r) => { setLatest(r); queryClient.invalidateQueries({ queryKey: ['agentSuggestions'] }) },
    onError: (e) => setError(errorMessage(e)),
  })
  const history = (runs.data || []).filter((r) => r.id !== latest?.id)

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2"><Bot className="w-7 h-7 text-blue-500 dark:text-blue-400" /> Copilote</h1>
        <p className="text-gray-500 dark:text-gray-400 mt-1">Décrivez ce qu'il faut faire. Le copilote enquête et prépare un plan ; rien ne change sans votre validation.</p>
      </div>

      {can('reconcile:run') && (suggestions.data || []).length > 0 && (
        <div className="card space-y-2">
          <h2 className="font-semibold flex items-center gap-2"><Lightbulb className="w-4 h-4 text-yellow-500 dark:text-yellow-400" /> Propositions après la surveillance de nuit</h2>
          {(suggestions.data || []).slice(0, 5).map((s) => (
            <div key={s.key} className="flex items-center justify-between gap-3 text-sm">
              <span>{s.message}</span>
              <button className="btn-secondary text-sm whitespace-nowrap" disabled={fromSuggestion.isPending}
                onClick={() => fromSuggestion.mutate(s.finding_ids)}>Préparer le plan</button>
            </div>
          ))}
        </div>
      )}

      <div className="card space-y-2">
        <textarea className="input" rows={3} value={message} onChange={(e) => setMessage(e.target.value)}
          placeholder="Ex. : Marie Durand arrive lundi en compta, même accès que Laura Petit." />
        {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-2 rounded text-sm">{error}</div>}
        <div className="flex justify-end">
          <button className="btn-primary flex items-center gap-2" disabled={message.trim().length < 3 || ask.isPending} onClick={() => ask.mutate()}>
            <Send className="w-4 h-4" /> {ask.isPending ? 'Le copilote enquête...' : 'Envoyer'}
          </button>
        </div>
      </div>

      {latest && <RunView key={latest.id} run={latest} />}
      {history.length > 0 && <h2 className="font-semibold text-gray-700 dark:text-gray-200">Historique</h2>}
      {history.map((r) => <RunView key={r.id} run={r} />)}
    </div>
  )
}
