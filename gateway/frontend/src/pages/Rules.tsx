/**
 * Rules.tsx - Regles d'attributs (RGL-01 a RGL-03).
 *
 * Chaque regle calcule un attribut cible (login, email, nom affiche, puis les
 * attributs de chaque systeme) a partir des donnees RH, par une expression Jinja2
 * executee en bac a sable. Les modifications sont versionnees et restaurables.
 * Un apercu montre ce que donnerait une arrivee avec les regles actives.
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileCode2, History, Play, Plus, Save } from 'lucide-react'
import {
  AttributeRule,
  RuleTarget,
  createRule,
  getRuleVersions,
  getRules,
  previewRules,
  restoreRule,
  testExpression,
  updateRule,
} from '../lib/api'
import { useAuthStore } from '../store/auth'

const TARGETS: { id: RuleTarget; label: string }[] = [
  { id: 'identity', label: 'Commun (login, email, nom affiché)' },
  { id: 'ldap', label: 'LDAP' },
  { id: 'odoo', label: 'Odoo (ERP)' },
  { id: 'keycloak', label: 'Keycloak (SSO)' },
  { id: 'intranet', label: 'Intranet' },
]
const SAMPLE = { first_name: 'Élodie', last_name: 'Dürand', department: 'FIN', job_title: 'Comptable', manager: 'julie.bernard' }
const errorMessage = (err: any) => err?.response?.data?.detail?.toString() || 'Erreur inattendue'

function RuleRow({ rule, canEdit }: { rule: AttributeRule; canEdit: boolean }) {
  const queryClient = useQueryClient()
  const [expression, setExpression] = useState(rule.expression)
  const [priority, setPriority] = useState(rule.priority)
  const [showHistory, setShowHistory] = useState(false)
  const [message, setMessage] = useState('')
  const dirty = expression !== rule.expression || priority !== rule.priority
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['rules'] })
  const save = useMutation({
    mutationFn: (changes: Partial<AttributeRule>) => updateRule(rule.id, changes),
    onSuccess: () => { setMessage(''); refresh() },
    onError: (e) => setMessage(errorMessage(e)),
  })
  const tryIt = useMutation({
    mutationFn: () => testExpression(expression, SAMPLE),
    onSuccess: (r) => setMessage(r.success ? `Résultat : ${r.value}` : r.error || ''),
  })
  const versions = useQuery({ queryKey: ['ruleVersions', rule.id, rule.version], queryFn: () => getRuleVersions(rule.id), enabled: showHistory })
  const restore = useMutation({ mutationFn: (v: number) => restoreRule(rule.id, v), onSuccess: (r) => { setExpression(r.expression); setPriority(r.priority); refresh() } })

  return (
    <tr className={rule.is_active ? '' : 'opacity-50'}>
      <td className="px-4 py-2 font-mono text-sm align-top">{rule.target_attribute}</td>
      <td className="px-4 py-2 align-top space-y-1">
        <input aria-label={'Expression pour ' + rule.target_attribute} className="input font-mono text-sm" value={expression} disabled={!canEdit} onChange={(e) => setExpression(e.target.value)} />
        {rule.description && <div className="text-xs text-gray-600">{rule.description}</div>}
        {message && <div className={`text-xs ${message.startsWith('Résultat') ? 'text-green-700' : 'text-red-700'}`}>{message}</div>}
        {showHistory && (
          <ul className="text-xs text-gray-600 space-y-1 border-t pt-1">
            {(versions.data || []).map((v) => (
              <li key={v.version} className="flex gap-2 items-center">
                <span>v{v.version}, {v.changed_by}, {new Date(v.changed_at).toLocaleString('fr-FR')} :</span>
                <code>{v.expression}</code>
                {canEdit && v.version !== rule.version && (
                  <button className="text-blue-600 hover:underline" onClick={() => restore.mutate(v.version)}>restaurer</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </td>
      <td className="px-4 py-2 align-top w-20">
        <input type="number" aria-label={'Priorité pour ' + rule.target_attribute} className="input text-sm" value={priority} disabled={!canEdit} onChange={(e) => setPriority(Number(e.target.value))} />
      </td>
      <td className="px-4 py-2 align-top text-xs text-gray-600 whitespace-nowrap">v{rule.version}<br />{rule.updated_by}</td>
      <td className="px-4 py-2 align-top whitespace-nowrap space-x-2">
        <button title="Essayer sur l'exemple" className="text-gray-600" onClick={() => tryIt.mutate()}><Play className="w-4 h-4 inline" /></button>
        <button aria-expanded={showHistory} title="Historique" className="text-gray-600" onClick={() => setShowHistory(!showHistory)}><History className="w-4 h-4 inline" /></button>
        {canEdit && dirty && (
          <button title="Enregistrer (nouvelle version)" className="text-blue-600" onClick={() => save.mutate({ expression, priority })}><Save className="w-4 h-4 inline" /></button>
        )}
        {canEdit && (
          <button className="text-xs text-gray-600 hover:underline" onClick={() => save.mutate({ is_active: !rule.is_active })}>
            {rule.is_active ? 'Désactiver' : 'Activer'}
          </button>
        )}
      </td>
    </tr>
  )
}

export default function Rules() {
  const can = useAuthStore((s) => s.can)
  const canEdit = can('config:write')
  const queryClient = useQueryClient()
  const rules = useQuery({ queryKey: ['rules'], queryFn: () => getRules() })
  const [sample, setSample] = useState<Record<string, string>>(SAMPLE)
  const preview = useMutation({ mutationFn: () => previewRules(sample) })
  const [draft, setDraft] = useState({ target_system: 'ldap' as RuleTarget, target_attribute: '', expression: '', priority: 50 })
  const [error, setError] = useState('')
  const create = useMutation({
    mutationFn: () => createRule(draft),
    onSuccess: () => { setDraft({ ...draft, target_attribute: '', expression: '' }); setError(''); queryClient.invalidateQueries({ queryKey: ['rules'] }) },
    onError: (e) => setError(errorMessage(e)),
  })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2"><FileCode2 className="w-7 h-7 text-blue-500" /> Règles d'attributs</h1>
        <p className="text-gray-600 mt-1">
          Calcul des attributs de chaque arrivée à partir des données RH. Expressions Jinja2 exécutées en bac à sable,
          par exemple <code>{'{{ first_name | normalize_name }}.{{ last_name | normalize_name }}'}</code>. Chaque modification crée une version.
        </p>
      </div>

      {TARGETS.map((target) => {
        const list = (rules.data || []).filter((r) => r.target_system === target.id)
        if (!list.length) return null
        return (
          <div key={target.id} className="card p-0 overflow-x-auto">
            <h2 className="px-4 pt-3 font-semibold">{target.label}</h2>
            <table className="w-full text-sm">
              <thead className="text-left text-gray-600"><tr>
                <th scope="col" className="px-4 py-2">Attribut</th><th scope="col" className="px-4 py-2">Expression</th><th scope="col" className="px-4 py-2">Priorité</th><th scope="col" className="px-4 py-2">Version</th><th scope="col"><span className="sr-only">Actions</span></th>
              </tr></thead>
              <tbody className="divide-y">{list.map((r) => <RuleRow key={`${r.id}-${r.version}`} rule={r} canEdit={canEdit} />)}</tbody>
            </table>
          </div>
        )
      })}

      {canEdit && (
        <div className="card space-y-2">
          <h2 className="font-semibold flex items-center gap-2"><Plus className="w-4 h-4" /> Nouvelle règle</h2>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
            <select aria-label="Système cible" className="input" value={draft.target_system} onChange={(e) => setDraft({ ...draft, target_system: e.target.value as RuleTarget })}>
              {TARGETS.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
            </select>
            <input className="input" aria-label="Attribut cible" placeholder="attribut (ex. title)" value={draft.target_attribute} onChange={(e) => setDraft({ ...draft, target_attribute: e.target.value })} />
            <input className="input font-mono md:col-span-2" aria-label="Expression de la règle" placeholder="{{ job_title }}" value={draft.expression} onChange={(e) => setDraft({ ...draft, expression: e.target.value })} />
          </div>
          {error && <div className="bg-red-50 text-red-700 p-2 rounded text-sm">{error}</div>}
          <div className="flex justify-end"><button className="btn-primary" disabled={!draft.target_attribute || !draft.expression} onClick={() => create.mutate()}>Ajouter</button></div>
        </div>
      )}

      <div className="card space-y-3">
        <h2 className="font-semibold">Aperçu d'une arrivée</h2>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
          {Object.keys(SAMPLE).map((k) => (
            <input key={k} aria-label={k} className="input text-sm" placeholder={k} value={sample[k] || ''} onChange={(e) => setSample({ ...sample, [k]: e.target.value })} />
          ))}
        </div>
        <button className="btn-secondary" onClick={() => preview.mutate()}>Calculer</button>
        {preview.data && (
          <div className="grid md:grid-cols-2 gap-3 text-sm">
            {Object.entries(preview.data.attributes).map(([target, attrs]) => (
              <div key={target} className="border rounded p-2">
                <div className="font-medium mb-1">{TARGETS.find((t) => t.id === target)?.label || target}</div>
                {Object.entries(attrs).map(([k, v]) => <div key={k}><span className="font-mono text-gray-600">{k}</span> = {v}</div>)}
              </div>
            ))}
            {preview.data.errors.map((e, i) => <div key={i} className="text-red-700">{e.target_system}.{e.attribute} : {e.error}</div>)}
          </div>
        )}
      </div>
    </div>
  )
}
