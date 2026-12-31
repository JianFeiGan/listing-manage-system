import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { routes } from '../index'
import Home from '../../views/Home.vue'
import Login from '../../views/Login.vue'

describe('router routes', () => {
  it('maps / to Home and /login to Login', () => {
    const home = routes.find((r) => r.path === '/')
    const login = routes.find((r) => r.path === '/login')
    expect(home?.component).toBe(Home)
    expect(login?.component).toBe(Login)
  })

  it('resolves /login and / through vue-router', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes })
    await router.push('/login')
    expect(router.currentRoute.value.name).toBe('login')
    await router.push('/')
    expect(router.currentRoute.value.name).toBe('home')
  })
})
