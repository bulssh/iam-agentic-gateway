/**
 * Rules.tsx - Regles d'attributs (RGL-01 a RGL-03).
 *
 * Chaque regle calcule un attribut cible (login, email, nom affiche, puis les
 * attributs de chaque systeme) a partir des donnees RH, par une expression Jinja2
 * executee en bac a sable. Les modifications sont versionnees et restaurables.
 * Un apercu montre ce que donnerait une arrivee avec les regles actives.
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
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
  { id: 'identity', get label() { return i18n.t('pages.rules.identityTarget') } },
  { id: 'ldap', label: 'LDAP' },
  { id: 'odoo', get label() { return i18n.t('pages.rules.odooTarget') } },
  { id: 'keycloak', get label() { return i18n.t('pages.rules.keycloakTarget') } },
  { id: 'intranet', get label() { return i18n.t('pages.rules.intranetTarget') } },
]
const SAMPLE = { first_name: 'Élodie', last_name: 'Dürand', department: 'FIN', get job_title() { return i18n.t('pages.rules.sampleJob') }, manager: 'julie.bernard' }
const errorMessage = (err: any) => err?.response?.data?.detail?.toString() || i18n.t('pages.rules.unexpected')

function RuleRow({ rule, canEdit }: { rule: AttributeRule; canEdit: boolean }) {
  const { t } = useTranslation()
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
    onSuccess: (r) => setMessage(r.success ? t('pages.rules.value', { value: r.value }) : r.error || ''),
  })
  const versions = useQuery({ queryKey: ['ruleVersions', rule.id, rule.version], queryFn: () => getRuleVersions(rule.id), enabled: showHistory })
  const restore = useMutation({ mutationFn: (v: number) => restoreRule(rule.id, v), onSuccess: (r) => { setExpression(r.expression); setPriority(r.priority); refresh() } })

  return (
    <tr className={rule.is_active ? '' : 'opacity-50'}>
      <td className="px-4 py-2 font-mono text-sm align-top">{rule.target_attribute}</td>
      <td className="px-4 py-2 align-top space-y-1">
        <input className="input font-mono text-sm" value={expression} disabled={!canEdit} onChange={(e) => setExpression(e.target.value)} />
        {rule.description && <div className="text-xs text-gray-500 dark:text-gray-400">{rule.description}</div>}
        {message && <div className={`text-xs ${message.startsWith(t('pages.rules.result')) ? 'text-green-700 dark:text-green-300' : 'text-red-700 dark:text-red-300'}`}>{message}</div>}
        {showHistory && (
          <ul className="text-xs text-gray-600 dark:text-gray-300 space-y-1 border-t pt-1">
            {(versions.data || []).map((v) => (
              <li key={v.version} className="flex gap-2 items-center">
                <span>v{v.version}, {v.changed_by}, {formatLocalDate(v.changed_at)} :</span>
                <code>{v.expression}</code>
                {canEdit && v.version !== rule.version && (
                  <button className="text-blue-600 dark:text-blue-400 hover:underline" onClick={() => restore.mutate(v.version)}>{t('pages.rules.restore')}</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </td>
      <td className="px-4 py-2 align-top w-20">
        <input type="number" className="input text-sm" value={priority} disabled={!canEdit} onChange={(e) => setPriority(Number(e.target.value))} />
      </td>
      <td className="px-4 py-2 align-top text-xs text-gray-500 dark:text-gray-400 whitespace-nowrap">v{rule.version}<br />{rule.updated_by}</td>
      <td className="px-4 py-2 align-top whitespace-nowrap space-x-2">
        <button title={t('pages.rules.try')} className="text-gray-600 dark:text-gray-300" onClick={() => tryIt.mutate()}><Play className="w-4 h-4 inline" /></button>
        <button title={t('pages.rules.history')} className="text-gray-600 dark:text-gray-300" onClick={() => setShowHistory(!showHistory)}><History className="w-4 h-4 inline" /></button>
        {canEdit && dirty && (
          <button title={t('pages.rules.saveVersion')} className="text-blue-600 dark:text-blue-400" onClick={() => save.mutate({ expression, priority })}><Save className="w-4 h-4 inline" /></button>
        )}
        {canEdit && (
          <button className="text-xs text-gray-600 dark:text-gray-300 hover:underline" onClick={() => save.mutate({ is_active: !rule.is_active })}>
            {rule.is_active ? t('users.disable') : t('users.enable')}
          </button>
        )}
      </td>
    </tr>
  )
}

export default function Rules() {
  const { t } = useTranslation()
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
        <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2"><FileCode2 className="w-7 h-7 text-blue-500 dark:text-blue-400" />{' '}{t('pages.rules.title')}</h1>
        <p className="text-gray-500 dark:text-gray-400 mt-1">
          {t('pages.rules.description')}{' '}<code>{'{{ first_name | normalize_name }}.{{ last_name | normalize_name }}'}</code>{t('pages.rules.newVersion')}
        </p>
      </div>

      {TARGETS.map((target) => {
        const list = (rules.data || []).filter((r) => r.target_system === target.id)
        if (!list.length) return null
        return (
          <div key={target.id} className="card p-0 overflow-x-auto">
            <h2 className="px-4 pt-3 font-semibold">{target.label}</h2>
            <table className="w-full text-sm">
              <thead className="text-left text-gray-500 dark:text-gray-400"><tr>
                <th className="px-4 py-2">{t('pages.rules.attribute')}</th><th className="px-4 py-2">{t('pages.rules.expression')}</th><th className="px-4 py-2">{t('pages.rules.priority')}</th><th className="px-4 py-2">{t('pages.rules.version')}</th><th />
              </tr></thead>
              <tbody className="divide-y">{list.map((r) => <RuleRow key={`${r.id}-${r.version}`} rule={r} canEdit={canEdit} />)}</tbody>
            </table>
          </div>
        )
      })}

      {canEdit && (
        <div className="card space-y-2">
          <h2 className="font-semibold flex items-center gap-2"><Plus className="w-4 h-4" />{' '}{t('pages.rules.newRule')}</h2>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
            <select className="input" value={draft.target_system} onChange={(e) => setDraft({ ...draft, target_system: e.target.value as RuleTarget })}>
              {TARGETS.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
            </select>
            <input className="input" placeholder={t('pages.rules.attributePlaceholder')} value={draft.target_attribute} onChange={(e) => setDraft({ ...draft, target_attribute: e.target.value })} />
            <input className="input font-mono md:col-span-2" placeholder="{{ job_title }}" value={draft.expression} onChange={(e) => setDraft({ ...draft, expression: e.target.value })} />
          </div>
          {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300 p-2 rounded text-sm">{error}</div>}
          <div className="flex justify-end"><button className="btn-primary" disabled={!draft.target_attribute || !draft.expression} onClick={() => create.mutate()}>{t('common.add')}</button></div>
        </div>
      )}

      <div className="card space-y-3">
        <h2 className="font-semibold">{t('pages.rules.preview')}</h2>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
          {Object.keys(SAMPLE).map((k) => (
            <input key={k} className="input text-sm" placeholder={k} value={sample[k] || ''} onChange={(e) => setSample({ ...sample, [k]: e.target.value })} />
          ))}
        </div>
        <button className="btn-secondary" onClick={() => preview.mutate()}>{t('pages.rules.compute')}</button>
        {preview.data && (
          <div className="grid md:grid-cols-2 gap-3 text-sm">
            {Object.entries(preview.data.attributes).map(([target, attrs]) => (
              <div key={target} className="border rounded p-2">
                <div className="font-medium mb-1">{TARGETS.find((t) => t.id === target)?.label || target}</div>
                {Object.entries(attrs).map(([k, v]) => <div key={k}><span className="font-mono text-gray-500 dark:text-gray-400">{k}</span> = {v}</div>)}
              </div>
            ))}
            {preview.data.errors.map((e, i) => <div key={i} className="text-red-700 dark:text-red-300">{e.target_system}.{e.attribute} : {e.error}</div>)}
          </div>
        )}
      </div>
    </div>
  )
}
