import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { dismissFinding, getFindings, getMonitoringRuns, openFindingRequest, runMonitoring, type Finding } from '../lib/api'
import { renderPage } from '../test/render'
import Monitoring from './Monitoring'

vi.mock('../lib/api', () => ({
  dismissFinding: vi.fn(),
  getFindings: vi.fn(),
  getMonitoringRuns: vi.fn(),
  getAgentRuns: vi.fn(),
  investigateFinding: vi.fn(),
  openFindingRequest: vi.fn(),
  rejectPlan: vi.fn(),
  runMonitoring: vi.fn(),
  validatePlan: vi.fn(),
}))

const constat: Finding = {
  id: 'constat-1', run_id: 'rapport-1', kind: 'sod_conflict', kind_label: 'Conflit SoD',
  severity: 'critical', priority: 90, rule_priority: 85, summary: 'Droits de paie incompatibles',
  explanation: 'Deux droits à examiner', details: {},
  proposed_action: {
    type: 'open_request', label: 'Retirer un rôle',
    request: { roles_to_remove: ['saisie'] }, choices: ['saisie', 'validation'],
  },
  status: 'open', operation_id: null, decided_by: null, comment: null,
  detected_at: null, last_seen_at: null, resolved_at: null,
}

beforeEach(() => {
  vi.mocked(getMonitoringRuns).mockResolvedValue([])
  vi.mocked(getFindings).mockImplementation(async (status) => status === 'open' ? [constat] : [])
})

describe('Surveillance', () => {
  it('ouvre une demande avec le rôle choisi après examen du constat', async () => {
    vi.mocked(openFindingRequest).mockResolvedValue({ finding: constat, request: { id: 'demande-1' } })
    const { utilisateur } = renderPage(<Monitoring />, { permissions: ['reconcile:run'] })
    await utilisateur.click(await screen.findByRole('button', { name: /Droits de paie incompatibles/ }))
    await utilisateur.selectOptions(screen.getByRole('combobox'), 'validation')
    await utilisateur.click(screen.getByRole('button', { name: 'Ouvrir la demande' }))

    expect(await screen.findByText(/Demande créée/)).toBeVisible()
    expect(openFindingRequest).toHaveBeenCalledWith('constat-1', ['validation'])
  })

  it('exige un motif avant d’écarter un constat', async () => {
    vi.mocked(dismissFinding).mockResolvedValue({ ...constat, status: 'dismissed' })
    const { utilisateur } = renderPage(<Monitoring />, { permissions: ['reconcile:run'] })
    await utilisateur.click(await screen.findByRole('button', { name: /Droits de paie incompatibles/ }))
    const ecarter = screen.getByRole('button', { name: 'Écarter' })
    expect(ecarter).toBeDisabled()
    await utilisateur.type(screen.getByPlaceholderText(/Raison pour écarter/), 'Déjà examiné')
    await utilisateur.click(ecarter)
    await waitFor(() => expect(dismissFinding).toHaveBeenCalledWith('constat-1', 'Déjà examiné'))
  })

  it('permet le filtrage en lecture seule et masque les mutations', async () => {
    const { utilisateur } = renderPage(<Monitoring />, { permissions: ['reconcile:read'] })
    await utilisateur.click(await screen.findByRole('button', { name: /Droits de paie incompatibles/ }))
    expect(screen.queryByRole('button', { name: 'Lancer maintenant' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ouvrir la demande' })).not.toBeInTheDocument()
    await utilisateur.click(screen.getByRole('button', { name: 'Écartés' }))
    await waitFor(() => expect(getFindings).toHaveBeenCalledWith('dismissed'))
    expect(await screen.findByText('Aucun constat.')).toBeVisible()
    expect(runMonitoring).not.toHaveBeenCalled()
  })
})
