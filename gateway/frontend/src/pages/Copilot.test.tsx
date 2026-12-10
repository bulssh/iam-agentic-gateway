import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { askCopilot, getAgentRuns, getAgentSuggestions, validatePlan, type AgentRunResult } from '../lib/api'
import { renderPage } from '../test/render'
import Copilot from './Copilot'

vi.mock('../lib/api', () => ({
  askCopilot: vi.fn(),
  getAgentRuns: vi.fn(),
  getAgentSuggestions: vi.fn(),
  planFromSuggestion: vi.fn(),
  rejectPlan: vi.fn(),
  validatePlan: vi.fn(),
}))

const plan: NonNullable<AgentRunResult['plan']> = {
  id: 'plan-1', status: 'proposed', decided_by: null, decided_at: null,
  actions: [
    { request_type: 'access', account_id: 'alice', reason: 'Remplacement', roles: ['fin'] },
    { request_type: 'mover', account_id: 'bilal', reason: 'Mutation', department: 'RH' },
  ],
}

const enquete: AgentRunResult = {
  id: 'enquete-1', kind: 'copilot', goal: 'Préparer les changements', user: 'alice',
  status: 'completed', steps: [], conclusion: { summary: 'Deux actions proposées' },
  started_at: null, finished_at: null, tokens: 10, plan,
}

beforeEach(() => {
  vi.mocked(getAgentRuns).mockResolvedValue([])
  vi.mocked(getAgentSuggestions).mockResolvedValue([])
})

describe('Copilote', () => {
  it('soumet un message puis valide uniquement les actions cochées', async () => {
    vi.mocked(askCopilot).mockResolvedValue(enquete)
    vi.mocked(validatePlan).mockResolvedValue({
      ...enquete,
      plan: { ...plan, status: 'modified', decided_by: 'alice', actions: [plan.actions[1]] },
    })
    const { utilisateur } = renderPage(<Copilot />, { username: 'alice', roles: ['hr'], permissions: ['workflow:open'] })
    const envoyer = screen.getByRole('button', { name: 'Envoyer' })
    expect(envoyer).toBeDisabled()
    await utilisateur.type(screen.getByRole('textbox'), 'Préparer les changements')
    await utilisateur.click(envoyer)

    expect(await screen.findByText('Deux actions proposées')).toBeVisible()
    expect(askCopilot).toHaveBeenCalledWith('Préparer les changements')
    expect(validatePlan).not.toHaveBeenCalled()
    await utilisateur.click(screen.getAllByRole('checkbox')[0])
    await utilisateur.click(screen.getByRole('button', { name: 'Valider les actions cochées' }))
    await waitFor(() => expect(validatePlan).toHaveBeenCalledWith('plan-1', [plan.actions[1]]))
    expect(await screen.findByText(/Modifié puis validé/)).toBeVisible()
  })

  it('affiche l’échec du copilote en conservant le message', async () => {
    vi.mocked(askCopilot).mockRejectedValue({ response: { data: { detail: 'Modèle indisponible' } } })
    const { utilisateur } = renderPage(<Copilot />)
    const message = screen.getByRole('textbox')
    await utilisateur.type(message, 'Étudier cette demande')
    await utilisateur.click(screen.getByRole('button', { name: 'Envoyer' }))
    expect(await screen.findByText('Modèle indisponible')).toBeVisible()
    expect(message).toHaveValue('Étudier cette demande')
  })
})
