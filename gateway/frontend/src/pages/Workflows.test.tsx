import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  approveWorkflow,
  createAccessRequest,
  getAccessRequest,
  getPendingApprovals,
  listAccessRequests,
  type AccessRequestDetail,
  type WorkflowInstance,
} from '../lib/api'
import { renderPage } from '../test/render'
import Workflows from './Workflows'

vi.mock('../lib/api', () => ({
  approveWorkflow: vi.fn(),
  cancelWorkflow: vi.fn(),
  createAccessRequest: vi.fn(),
  getAccessRequest: vi.fn(),
  getPendingApprovals: vi.fn(),
  getRequestRisk: vi.fn(),
  getWorkflowConfigs: vi.fn(),
  listAccessRequests: vi.fn(),
  rejectWorkflow: vi.fn(),
  rerunRequestRisk: vi.fn(),
  retryAccessRequest: vi.fn(),
}))

const circuit: WorkflowInstance = {
  id: 'circuit-1', operation_id: 'demande-1', request_type: 'access', requested_by: 'rh-test',
  status: 'pending', current_level: 1, total_levels: 1, current_level_name: 'Manager', current_level_role: 'manager',
  levels: [{ level: 1, role: 'manager', name: 'Manager', timeout_hours: 24 }],
  request_data: { account_id: 'alice', manager: 'manager-test' },
  started_at: null, completed_at: null, expires_at: null, closed_by: null,
}

const demande: AccessRequestDetail = {
  id: 'demande-1', request_type: 'access', status: 'AWAITING_APPROVAL', account_id: 'alice',
  input_attributes: { roles: ['fin'], justification: 'Remplacement' }, requested_by: 'rh-test',
  error_message: null, created_at: null, workflow: circuit, decisions: [],
}

beforeEach(() => {
  vi.mocked(listAccessRequests).mockResolvedValue([])
  vi.mocked(getPendingApprovals).mockResolvedValue([circuit])
  vi.mocked(getAccessRequest).mockResolvedValue(demande)
})

describe('Demandes et approbations', () => {
  it('crée une demande avec les rôles et les champs saisis', async () => {
    vi.mocked(createAccessRequest).mockResolvedValue(demande)
    const { utilisateur } = renderPage(<Workflows />, { permissions: ['workflow:open'] })
    await utilisateur.click(screen.getByRole('button', { name: 'Nouvelle demande' }))
    await utilisateur.click(screen.getByRole('button', { name: /^Demande d.accès$/ }))
    await utilisateur.type(screen.getByPlaceholderText(/Identifiant du compte/), 'alice')
    await utilisateur.type(screen.getByPlaceholderText(/R.les demand.s/), 'fin,  lecture')
    await utilisateur.type(screen.getByPlaceholderText(/Justification/), 'Remplacement')
    await utilisateur.click(screen.getByRole('button', { name: 'Envoyer la demande' }))

    expect(await screen.findByRole('heading', { name: /alice/ })).toBeVisible()
    expect(createAccessRequest).toHaveBeenCalledTimes(1)
    expect(vi.mocked(createAccessRequest).mock.calls[0][0]).toEqual({
      request_type: 'access', account_id: 'alice', roles: ['fin', 'lecture'], roles_to_remove: [],
      justification: 'Remplacement',
    })
  })

  it('écarte les champs de l’arrivée quand la demande devient un départ', async () => {
    vi.mocked(createAccessRequest).mockClear().mockResolvedValue(demande)
    const { utilisateur } = renderPage(<Workflows />, { permissions: ['workflow:open'] })
    await utilisateur.click(screen.getByRole('button', { name: 'Nouvelle demande' }))
    await utilisateur.click(screen.getByRole('button', { name: /^Arrivée$/ }))
    await utilisateur.type(screen.getByPlaceholderText(/Pr.nom/), 'Élodie')
    await utilisateur.type(screen.getByPlaceholderText(/R.les/), 'finance')
    await utilisateur.click(screen.getByRole('button', { name: /^Départ$/ }))
    await utilisateur.type(screen.getByPlaceholderText(/Identifiant du compte/), 'alice')
    await utilisateur.click(screen.getByRole('button', { name: 'Envoyer la demande' }))
    await waitFor(() => expect(createAccessRequest).toHaveBeenCalledTimes(1))
    expect(vi.mocked(createAccessRequest).mock.calls[0][0]).toEqual({
      request_type: 'leaver', account_id: 'alice', roles: [], roles_to_remove: [],
    })
  })

  it('transmet la décision du manager au circuit sélectionné', async () => {
    const { utilisateur } = renderPage(<Workflows />, {
      username: 'manager-test', roles: ['manager'], permissions: ['workflow:approve'],
    })
    await utilisateur.click(await screen.findByRole('button', { name: /Demande d.accès : alice/ }))
    await utilisateur.type(await screen.findByPlaceholderText(/Commentaire/), 'Accord')
    await utilisateur.click(screen.getByRole('button', { name: 'Approuver' }))

    await waitFor(() => expect(approveWorkflow).toHaveBeenCalledWith('circuit-1', 'Accord'))
  })

  it('masque la création et la file de validation en lecture seule', async () => {
    renderPage(<Workflows />, { roles: ['auditor'], permissions: ['workflow:read'] })
    expect(await screen.findByText('Aucune demande.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Nouvelle demande' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /A valider/ })).not.toBeInTheDocument()
    expect(getPendingApprovals).not.toHaveBeenCalled()
  })
})
