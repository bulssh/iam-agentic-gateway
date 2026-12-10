import { screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { getMe, login } from '../lib/api'
import { useAuthStore } from '../store/auth'
import { renderPage } from '../test/render'
import Login from './Login'

vi.mock('../lib/api', () => ({ getMe: vi.fn(), login: vi.fn() }))

function ouvrirConnexion() {
  return renderPage(
    <Routes>
      <Route path="/" element={<Login />} />
      <Route path="/dashboard" element={<h2>Accueil connecté</h2>} />
      <Route path="/change-password" element={<h2>Changement obligatoire</h2>} />
    </Routes>,
  )
}

describe('Connexion', () => {
  it.each([
    [false, 'Accueil connecté'],
    [true, 'Changement obligatoire'],
  ])('charge les droits et redirige après connexion (%s)', async (provisoire, destination) => {
    vi.mocked(login).mockResolvedValue({
      access_token: 'jeton-fictif',
      token_type: 'bearer',
      expires_in: 900,
      must_change_password: provisoire,
    })
    vi.mocked(getMe).mockImplementation(async () => {
      expect(useAuthStore.getState().token).toBe('jeton-fictif')
      return { username: 'alice', roles: ['manager'], permissions: ['workflow:approve'], must_change_password: provisoire }
    })
    const { utilisateur } = ouvrirConnexion()
    await utilisateur.type(screen.getByPlaceholderText('admin'), 'alice')
    await utilisateur.type(screen.getByPlaceholderText('********'), 'mot-de-passe-test')
    await utilisateur.click(screen.getByRole('button', { name: 'Se connecter' }))

    expect(await screen.findByRole('heading', { name: destination })).toBeVisible()
    expect(login).toHaveBeenCalledWith('alice', 'mot-de-passe-test')
    expect(useAuthStore.getState().can('workflow:approve')).toBe(true)
  })

  it('affiche le refus et permet une nouvelle tentative', async () => {
    vi.mocked(login).mockRejectedValue({ response: { data: { detail: 'Identifiants invalides' } } })
    const { utilisateur } = ouvrirConnexion()
    await utilisateur.type(screen.getByPlaceholderText('admin'), 'alice')
    await utilisateur.type(screen.getByPlaceholderText('********'), 'incorrect')
    await utilisateur.click(screen.getByRole('button', { name: 'Se connecter' }))

    expect(await screen.findByText('Identifiants invalides')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Se connecter' })).toBeEnabled()
    expect(getMe).not.toHaveBeenCalled()
  })
})
