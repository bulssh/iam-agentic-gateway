import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { afterEach, describe, expect, it, vi } from 'vitest'
import api, { approveWorkflow, getFindings, getMe, getRequestRisk, login, testLlmProvider } from './api'
import { useAuthStore } from '../store/auth'

const adapterInitial = api.defaults.adapter
const compte = { username: 'alice', roles: ['manager'], permissions: [], must_change_password: false }

function reponse(config: InternalAxiosRequestConfig, status: number, data?: unknown): AxiosResponse {
  return { config, status, statusText: '', data, headers: {} }
}

function refuser(status: number, detail?: string) {
  api.defaults.adapter = async (config) => {
    throw new AxiosError('Refus simulé', undefined, config, undefined, reponse(config, status, { detail }))
  }
}

afterEach(() => {
  api.defaults.adapter = adapterInitial
})

describe('Client HTTP', () => {
  it('encode la connexion comme un formulaire et utilise le jeton pour /me', async () => {
    const envoyer = vi.fn(async (config: InternalAxiosRequestConfig) => reponse(config, 200,
      config.url === '/admin/token' ? { access_token: 'jeton-test' } : compte))
    api.defaults.adapter = envoyer

    const { access_token: token } = await login('alice+test', 'Mot de passe & test')
    const requeteConnexion = envoyer.mock.calls[0][0]
    expect(requeteConnexion.url).toBe('/admin/token')
    expect(requeteConnexion.headers.get('Content-Type')).toContain('application/x-www-form-urlencoded')
    expect(requeteConnexion.headers.has('Authorization')).toBe(false)
    expect(Object.fromEntries(new URLSearchParams(requeteConnexion.data))).toEqual({
      username: 'alice+test', password: 'Mot de passe & test',
    })

    useAuthStore.getState().login(token, compte)
    await expect(getMe()).resolves.toEqual(compte)
    expect(envoyer.mock.calls[1][0].headers.get('Authorization')).toBe('Bearer jeton-test')
  })

  it('efface la session et redirige après un 401 sur une route protégée', async () => {
    const location = { href: '/dashboard', pathname: '/dashboard' }
    vi.stubGlobal('window', { location })
    useAuthStore.getState().login('jeton-expire', compte)
    refuser(401)
    await expect(getMe()).rejects.toBeInstanceOf(AxiosError)
    expect(useAuthStore.getState().token).toBeNull()
    expect(location.href).toBe('/login')
  })

  it('laisse l’écran de connexion gérer un refus des identifiants', async () => {
    const location = { href: '/login', pathname: '/login' }
    vi.stubGlobal('window', { location })
    useAuthStore.getState().login('jeton-test', compte)
    refuser(401)
    await expect(login('alice', 'incorrect')).rejects.toBeInstanceOf(AxiosError)
    expect(useAuthStore.getState().token).toBe('jeton-test')
    expect(location.href).toBe('/login')
  })

  it('redirige vers le changement obligatoire après un 403 dédié', async () => {
    const location = { href: '/dashboard', pathname: '/dashboard' }
    vi.stubGlobal('window', { location })
    refuser(403, 'password_change_required')
    await expect(getMe()).rejects.toBeInstanceOf(AxiosError)
    expect(location.href).toBe('/change-password')
  })

  it('conserve les paramètres de la surveillance et du workflow', async () => {
    const envoyer = vi.fn(async (config: InternalAxiosRequestConfig) => reponse(config, 200, []))
    api.defaults.adapter = envoyer
    await getFindings('dismissed')
    await approveWorkflow('wf-1', 'Accord')
    await testLlmProvider()
    expect(envoyer.mock.calls[0][0]).toMatchObject({
      url: '/monitoring/findings', method: 'get', params: { status: 'dismissed' },
    })
    expect(envoyer.mock.calls[1][0]).toMatchObject({ url: '/workflow/instances/wf-1/approve', method: 'post' })
    expect(JSON.parse(envoyer.mock.calls[1][0].data)).toEqual({ comments: 'Accord' })
    expect(envoyer.mock.calls[2][0]).toMatchObject({ url: '/ai/test', timeout: 400000 })
  })

  it('représente une analyse de risque encore indisponible par null', async () => {
    api.defaults.adapter = async (config) => {
      expect(config.url).toBe('/requests/test/risk')
      return reponse(config, 204, '')
    }
    await expect(getRequestRisk('test')).resolves.toBeNull()
  })
})
