import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getAiSettings, saveLlmProvider, testLlmProvider, type AiSettings as Reglages } from '../lib/api'
import { renderPage } from '../test/render'
import AiSettings from './AiSettings'

vi.mock('../lib/api', () => ({
  activateLlmProvider: vi.fn(),
  deleteLlmProvider: vi.fn(),
  getAiSettings: vi.fn(),
  reindexVectors: vi.fn(),
  saveLlmProvider: vi.fn(),
  testLlmProvider: vi.fn(),
}))

const env = { base_url: 'https://modele.example.test/v1', model: 'modele-test', has_key: false, structured_output: 'json_schema' }
const reglages: Reglages = {
  active: { name: 'env', local: false, ...env },
  providers: [],
  env_default: env,
  usage: {
    limits: { requests_per_minute: 30 }, used: { requests_per_minute: 1 },
    ok_today: 1, failed_today: 0, exhausted: [], applied: true,
  },
  embeddings: { model: null, dim: null, vector_store: { status: 'disconnected' } },
  encryption_available: true,
}

beforeEach(() => {
  vi.mocked(getAiSettings).mockResolvedValue(reglages)
})

describe('Réglages IA', () => {
  it('enregistre le préréglage Ollama en préservant la clé existante', async () => {
    vi.mocked(saveLlmProvider).mockResolvedValue({ saved: true })
    const { utilisateur } = renderPage(<AiSettings />, { permissions: ['config:write'] })
    await utilisateur.click(await screen.findByRole('button', { name: 'ollama' }))
    expect(screen.getByLabelText(/URL de l'API/)).toHaveValue('http://host.docker.internal:11434/v1')
    expect(screen.getByLabelText(/Sortie structurée/)).toHaveValue('json_object')
    await utilisateur.click(screen.getByRole('button', { name: 'Enregistrer' }))

    await waitFor(() => expect(saveLlmProvider).toHaveBeenCalledWith('ollama', {
      base_url: 'http://host.docker.internal:11434/v1',
      model: 'qwen3:4b-instruct-2507-q4_K_M',
      structured_output: 'json_object',
    }))
    expect(await screen.findByText(/Enregistré. Activez-le/)).toBeVisible()
  })

  it('affiche le résultat JSON et l’échec distinct de l’appel d’outils', async () => {
    vi.mocked(testLlmProvider).mockResolvedValue({
      ok: true, model: 'modele-test', latency_ms: 10, message: 'Connexion établie',
      tools_ok: false, tools_error: 'Outil absent',
    })
    const { utilisateur } = renderPage(<AiSettings />, { permissions: ['config:write'] })
    await utilisateur.click(await screen.findByRole('button', { name: 'Tester la connexion' }))
    expect(await screen.findByText(/Sortie JSON : Connexion établie/)).toBeVisible()
    expect(screen.getByText(/Appel d'outils : Outil absent/)).toBeVisible()
  })

  it('affiche les réglages sans commandes de modification en lecture seule', async () => {
    renderPage(<AiSettings />, { roles: ['auditor'], permissions: ['config:read'] })
    expect(await screen.findByRole('heading', { name: 'Réglages IA' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Tester la connexion' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Enregistrer' })).not.toBeInTheDocument()
  })
})
