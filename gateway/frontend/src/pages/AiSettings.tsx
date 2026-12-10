/**
 * AiSettings.tsx - Reglages IA (IA niveau 0, IA-11).
 *
 * - Fournisseur LLM actif (Groq, Ollama ou autre service au format OpenAI) :
 *   URL, modele, cle API (chiffree en base, jamais reaffichee), mode de sortie.
 *   Un modele local (Ollama) n'a pas de quota : voir docs/IA_LOCALE.md.
 * - Consommation du jour face aux limites du fournisseur (mode degrade au-dela).
 * - Modele d'embedding local et base vectorielle (reconstruction depuis PostgreSQL).
 */
import { formatLocalNumber } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, CheckCircle, Database, KeyRound, Play, RefreshCw, Trash2, XCircle } from 'lucide-react'
import {
  activateLlmProvider,
  deleteLlmProvider,
  getAiSettings,
  reindexVectors,
  saveLlmProvider,
  testLlmProvider,
} from '../lib/api'
import { useAuthStore } from '../store/auth'

const PRESETS: Record<string, { base_url: string; model: string; structured_output: 'json_schema' | 'json_object' }> = {
  groq: { base_url: 'https://api.groq.com/openai/v1', model: 'openai/gpt-oss-120b', structured_output: 'json_schema' },
  // Ollama sur la machine hote (guide : docs/IA_LOCALE.md). Modele conseille pour 8 Go de VRAM ;
  // alternative plus lourde, en francais natif : ministral-3:8b.
  ollama: {
    base_url: 'http://host.docker.internal:11434/v1',
    model: 'qwen3:4b-instruct-2507-q4_K_M',
    structured_output: 'json_object',
  },
}

const LIMIT_LABELS: Record<string, string> = {
  get requests_per_minute() { return i18n.t('pages.aiSettings.requestsPerMinute') },
  get requests_per_day() { return i18n.t('pages.aiSettings.requestsPerDay') },
  get tokens_per_minute() { return i18n.t('pages.aiSettings.tokensPerMinute') },
  get tokens_per_day() { return i18n.t('pages.aiSettings.tokensPerDay') },
}

const errorMessage = (err: unknown) =>
  (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? i18n.t('pages.aiSettings.failure')

export default function AiSettings() {
  const { t } = useTranslation()
  const can = useAuthStore((s) => s.can)
  const canWrite = can('config:write')
  const queryClient = useQueryClient()
  const { data, isLoading } = useQuery({ queryKey: ['aiSettings'], queryFn: getAiSettings, refetchInterval: 30000 })

  const [form, setForm] = useState({
    name: 'groq',
    ...PRESETS.groq,
    api_key: '',
  })

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['aiSettings'] })

  const save = useMutation({
    mutationFn: () =>
      saveLlmProvider(form.name, {
        base_url: form.base_url,
        model: form.model,
        structured_output: form.structured_output,
        ...(form.api_key ? { api_key: form.api_key } : {}),
      }),
    onSuccess: () => {
      setForm({ ...form, api_key: '' })
      refresh()
    },
  })
  const activate = useMutation({ mutationFn: activateLlmProvider, onSuccess: refresh })
  const remove = useMutation({ mutationFn: deleteLlmProvider, onSuccess: refresh })
  const test = useMutation({ mutationFn: testLlmProvider, onSuccess: refresh })
  const reindex = useMutation({ mutationFn: reindexVectors, onSuccess: refresh })

  if (isLoading || !data) return <div className="text-gray-500 dark:text-gray-400">{t('pages.aiSettings.loading')}</div>

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
          <Bot className="w-8 h-8 text-gray-400" />
          {t('nav.aiSettings')}
        </h1>
        <p className="text-gray-500 dark:text-gray-400 mt-1">
          {t('pages.aiSettings.description')}
        </p>
      </div>

      {/* Fournisseur actif */}
      <div className="card space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">{t('pages.aiSettings.activeProvider')}</h2>
          {canWrite && (
            <button
              onClick={() => test.mutate()}
              disabled={test.isPending}
              className="btn-secondary flex items-center gap-2"
            >
              <Play className="w-4 h-4" /> {test.isPending ? t('pages.aiSettings.testing') : t('pages.aiSettings.test')}
            </button>
          )}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-sm">
          <div>
            <p className="text-gray-500 dark:text-gray-400">{t('common.name')}</p>
            <p className="font-medium">
              {data.active.name === 'env' ? t('pages.aiSettings.environment') : data.active.name}
              {data.active.local && (
                <span className="ml-2 text-xs px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-900/40 text-blue-700 dark:text-blue-300">{t('pages.aiSettings.local')}</span>
              )}
            </p>
          </div>
          <div>
            <p className="text-gray-500 dark:text-gray-400">{t('pages.aiSettings.model')}</p>
            <p className="font-mono text-xs">{data.active.model}</p>
          </div>
          <div>
            <p className="text-gray-500 dark:text-gray-400">URL</p>
            <p className="font-mono text-xs break-all">{data.active.base_url}</p>
          </div>
          <div>
            <p className="text-gray-500 dark:text-gray-400">{t('pages.aiSettings.apiKey')}</p>
            <p className={data.active.has_key ? 'text-green-600 dark:text-green-400' : 'text-orange-600'}>
              {data.active.has_key ? t('pages.aiSettings.stored') : t('pages.aiSettings.missing')}
            </p>
          </div>
        </div>
        {test.isPending && data.active.local && (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {t('pages.aiSettings.loadingLocal')}
          </p>
        )}
        {test.isError && <p className="text-sm text-red-600 dark:text-red-400">{errorMessage(test.error)}</p>}
        {test.data && (
          <div className="text-sm space-y-1">
            <p className={`flex items-center gap-2 ${test.data.ok ? 'text-green-700 dark:text-green-300' : 'text-red-600 dark:text-red-400'}`}>
              {test.data.ok ? <CheckCircle className="w-4 h-4" /> : <XCircle className="w-4 h-4" />}
              {test.data.ok
                ? t('pages.aiSettings.jsonOutput', { message: test.data.message, model: test.data.model, latency: test.data.latency_ms })
                : test.data.error}
            </p>
            {test.data.ok && (
              <p className={`flex items-center gap-2 ${test.data.tools_ok ? 'text-green-700 dark:text-green-300' : 'text-orange-600'}`}>
                {test.data.tools_ok ? <CheckCircle className="w-4 h-4" /> : <XCircle className="w-4 h-4" />}
                {test.data.tools_ok
                  ? t('pages.aiSettings.toolsOk', { latency: test.data.tools_latency_ms })
                  : t('pages.aiSettings.toolsFailed', { error: test.data.tools_error ?? t('pages.aiSettings.toolError') })}
              </p>
            )}
          </div>
        )}
      </div>

      {/* Consommation */}
      <div className="card">
        <h2 className="font-semibold mb-3">
          {data.usage.applied ? t('pages.aiSettings.usageLimited') : t('pages.aiSettings.usageLocal')}
        </h2>
        {!data.usage.applied && (
          <p className="text-sm text-gray-600 dark:text-gray-300 mb-3">
            {t('pages.aiSettings.localQuota')}
          </p>
        )}
        <div className={`grid grid-cols-2 md:grid-cols-4 gap-4 ${data.usage.applied ? '' : 'hidden'}`}>
          {Object.entries(data.usage.limits).map(([key, limit]) => {
            const used = data.usage.used[key] ?? 0
            const pct = Math.min(100, Math.round((used / limit) * 100))
            return (
              <div key={key}>
                <p className="text-sm text-gray-500 dark:text-gray-400">{LIMIT_LABELS[key] ?? key}</p>
                <p className="font-semibold">
                  {formatLocalNumber(used)} / {formatLocalNumber(limit)}
                </p>
                <div className="h-2 bg-gray-100 dark:bg-gray-800 rounded mt-1">
                  <div
                    className={`h-2 rounded ${pct >= 90 ? 'bg-red-500' : pct >= 70 ? 'bg-orange-400' : 'bg-green-500'}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            )
          })}
        </div>
        <p className="text-xs text-gray-500 dark:text-gray-400 mt-3">
          {t('pages.aiSettings.usageToday', { successful: data.usage.ok_today, failed: data.usage.failed_today })}
          {data.usage.applied &&
            data.usage.exhausted.length > 0 &&
            (' ' + t('pages.aiSettings.limitReached'))}
          {!data.usage.applied && ' ' + t('pages.aiSettings.dayTokens', { tokens: formatLocalNumber(data.usage.used.tokens_per_day ?? 0) })}
        </p>
      </div>

      {/* Fournisseurs enregistres */}
      <div className="card">
        <h2 className="font-semibold mb-3">{t('pages.aiSettings.providers')}</h2>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 dark:text-gray-400 border-b">
              <th className="py-2">{t('common.name')}</th>
              <th className="py-2">{t('pages.aiSettings.model')}</th>
              <th className="py-2">{t('pages.aiSettings.output')}</th>
              <th className="py-2">{t('pages.aiSettings.key')}</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            <tr className="border-b border-gray-100 dark:border-gray-700">
              <td className="py-2">{t('pages.aiSettings.defaultEnvironment')}</td>
              <td className="py-2 font-mono text-xs">{data.env_default.model}</td>
              <td className="py-2">{data.env_default.structured_output}</td>
              <td className="py-2">{data.env_default.has_key ? t('common.yes') : t('common.no')}</td>
              <td className="py-2 text-right">
                {data.active.name === 'env' ? (
                  <span className="text-green-600 dark:text-green-400 text-xs">{t('pages.aiSettings.active')}</span>
                ) : (
                  canWrite && (
                    <button onClick={() => activate.mutate('env')} className="text-primary-600 text-xs hover:underline">
                      {t('pages.aiSettings.activate')}
                    </button>
                  )
                )}
              </td>
            </tr>
            {data.providers.map((p) => (
              <tr key={p.name} className="border-b border-gray-100 dark:border-gray-700">
                <td className="py-2">{p.name}</td>
                <td className="py-2 font-mono text-xs">{p.model}</td>
                <td className="py-2">{p.structured_output}</td>
                <td className="py-2">{p.has_key ? t('common.yes') : t('common.no')}</td>
                <td className="py-2 text-right space-x-3">
                  {p.is_active ? (
                    <span className="text-green-600 dark:text-green-400 text-xs">{t('pages.aiSettings.active')}</span>
                  ) : (
                    canWrite && (
                      <button onClick={() => activate.mutate(p.name)} className="text-primary-600 text-xs hover:underline">
                        {t('pages.aiSettings.activate')}
                      </button>
                    )
                  )}
                  {canWrite && (
                    <button
                      onClick={() => setForm({ name: p.name, base_url: p.base_url, model: p.model, structured_output: p.structured_output, api_key: '' })}
                      className="text-gray-600 dark:text-gray-300 text-xs hover:underline"
                    >
                      {t('common.edit')}
                    </button>
                  )}
                  {canWrite && !p.is_active && (
                    <button onClick={() => remove.mutate(p.name)} className="text-red-600 dark:text-red-400 text-xs" title={t('common.delete')}>
                      <Trash2 className="w-4 h-4 inline" />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {(activate.isError || remove.isError) && (
          <p className="text-sm text-red-600 dark:text-red-400 mt-2">{errorMessage(activate.error ?? remove.error)}</p>
        )}
      </div>

      {canWrite && (
        <div className="card space-y-3">
          <h2 className="font-semibold flex items-center gap-2">
            <KeyRound className="w-5 h-5 text-gray-400" />{' '}{t('pages.aiSettings.editProvider')}
          </h2>
          <div className="flex gap-2 text-sm">
            {t('pages.aiSettings.presets')}
            {Object.keys(PRESETS).map((k) => (
              <button
                key={k}
                onClick={() => setForm({ ...form, name: k, ...PRESETS[k] })}
                className="text-primary-600 hover:underline"
              >
                {k}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="text-sm">
              {t('common.name')}
              <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value.toLowerCase() })} />
            </label>
            <label className="text-sm">
              {t('pages.aiSettings.model')}
              <input className="input" value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} />
            </label>
            <label className="text-sm md:col-span-2">
              {t('pages.aiSettings.baseUrl')}
              <input className="input" value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} />
            </label>
            <label className="text-sm">
              {t('pages.aiSettings.apiKey')}{' '}{data.encryption_available ? t('pages.aiSettings.keepKey') : t('pages.aiSettings.encryptionUnavailable')}
              <input
                className="input"
                type="password"
                autoComplete="off"
                disabled={!data.encryption_available}
                value={form.api_key}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })}
              />
            </label>
            <label className="text-sm">
              {t('pages.aiSettings.structuredOutput')}
              <select
                className="input"
                value={form.structured_output}
                onChange={(e) => setForm({ ...form, structured_output: e.target.value as 'json_schema' | 'json_object' })}
              >
                <option value="json_schema">{t('pages.aiSettings.strictSchema')}</option>
                <option value="json_object">{t('pages.aiSettings.jsonObject')}</option>
              </select>
              <span className="text-xs text-gray-500 dark:text-gray-400">
                {t('pages.aiSettings.ollamaSchema')}
              </span>
            </label>
          </div>
          <div className="flex items-center gap-3">
            <button onClick={() => save.mutate()} disabled={save.isPending} className="btn-primary">
              {t('common.save')}
            </button>
            {save.isSuccess && <span className="text-sm text-green-600 dark:text-green-400">{t('pages.aiSettings.saved')}</span>}
            {save.isError && <span className="text-sm text-red-600 dark:text-red-400">{errorMessage(save.error)}</span>}
          </div>
        </div>
      )}

      {/* Embeddings */}
      <div className="card space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold flex items-center gap-2">
            <Database className="w-5 h-5 text-gray-400" />{' '}{t('pages.aiSettings.embeddings')}
          </h2>
          {canWrite && (
            <button
              onClick={() => reindex.mutate()}
              disabled={reindex.isPending}
              className="btn-secondary flex items-center gap-2"
            >
              <RefreshCw className={`w-4 h-4 ${reindex.isPending ? 'animate-spin' : ''}`} />{' '}{t('pages.aiSettings.rebuild')}
            </button>
          )}
        </div>
        <p className="text-sm">
          {t('pages.aiSettings.embeddingModel')}{' '}<span className="font-mono text-xs">{data.embeddings.model ?? t('pages.aiSettings.unavailable')}</span>
          {data.embeddings.dim && ' ' + t('pages.aiSettings.dimensions', { count: data.embeddings.dim })}
        </p>
        <p className="text-sm">
          {t('pages.aiSettings.qdrant')}{' '}{data.embeddings.vector_store.status === 'connected' ? t('pages.aiSettings.connected') : t('pages.aiSettings.vectorStatus.' + data.embeddings.vector_store.status, { defaultValue: data.embeddings.vector_store.status })}
          {data.embeddings.vector_store.points &&
            ` · ${Object.entries(data.embeddings.vector_store.points)
              .map(([k, v]) => `${k} : ${v}`)
              .join(', ')}`}
        </p>
        {reindex.data && (
          <p className="text-sm text-green-700 dark:text-green-300">
            {t('pages.aiSettings.reindexed')}{' '}{Object.entries(reindex.data.indexed).map(([k, v]) => `${k} ${v}`).join(', ')}
          </p>
        )}
        {reindex.isError && <p className="text-sm text-red-600 dark:text-red-400">{errorMessage(reindex.error)}</p>}
      </div>
    </div>
  )
}
