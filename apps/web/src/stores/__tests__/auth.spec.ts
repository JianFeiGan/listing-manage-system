import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiClient } from '../../api/client'
import { useAuthStore } from '../auth'

// 简易内存版 localStorage：Node 26 内置的 localStorage 全局变量在未指定 --localstorage-file 时不可用，
// 用 stubGlobal 保证不同 Node 版本下都能测试持久化逻辑
function createMemoryStorage(): Storage {
  const data = new Map<string, string>()
  return {
    get length() {
      return data.size
    },
    clear: () => data.clear(),
    getItem: (key: string) => data.get(key) ?? null,
    key: (index: number) => Array.from(data.keys())[index] ?? null,
    removeItem: (key: string) => {
      data.delete(key)
    },
    setItem: (key: string, value: string) => {
      data.set(key, value)
    },
  }
}

describe('auth store', () => {
  let storage: Storage

  beforeEach(() => {
    storage = createMemoryStorage()
    vi.stubGlobal('localStorage', storage)
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('login posts credentials and stores tokens', async () => {
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer' },
    })
    const store = useAuthStore()

    await store.login('a@acme.com', 'secret123', 'acme')

    expect(post).toHaveBeenCalledWith('/api/v1/auth/login', {
      email: 'a@acme.com',
      password: 'secret123',
      tenant_slug: 'acme',
    })
    expect(store.accessToken).toBe('access-1')
    expect(store.refreshToken).toBe('refresh-1')
    expect(storage.getItem('lms_access_token')).toBe('access-1')
    expect(storage.getItem('lms_refresh_token')).toBe('refresh-1')

    store.logout()
    expect(store.accessToken).toBe('')
    expect(store.refreshToken).toBe('')
    expect(storage.getItem('lms_access_token')).toBeNull()
    expect(storage.getItem('lms_refresh_token')).toBeNull()
  })

  it('login passes explicit tenant_slug', async () => {
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'a', refresh_token: 'r', token_type: 'bearer' },
    })
    const store = useAuthStore()

    await store.login('a@acme.com', 'secret123', 'acme')

    expect(post).toHaveBeenCalledWith('/api/v1/auth/login', {
      email: 'a@acme.com',
      password: 'secret123',
      tenant_slug: 'acme',
    })
  })

  it('login rejects without tenant_slug and does not call api', async () => {
    const post = vi.spyOn(apiClient, 'post')
    const store = useAuthStore()

    await expect(store.login('a@acme.com', 'secret123')).rejects.toThrow('请输入租户标识')
    await expect(store.login('a@acme.com', 'secret123', '   ')).rejects.toThrow(
      '请输入租户标识',
    )
    expect(post).not.toHaveBeenCalled()
    expect(store.accessToken).toBe('')
  })

  it('initializes state from existing localStorage tokens', () => {
    storage.setItem('lms_access_token', 'saved-access')
    storage.setItem('lms_refresh_token', 'saved-refresh')
    const store = useAuthStore()
    expect(store.accessToken).toBe('saved-access')
    expect(store.refreshToken).toBe('saved-refresh')
  })

  it('does not crash when localStorage throws on read or write', async () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new DOMException('denied', 'SecurityError')
      },
      setItem: () => {
        throw new DOMException('full', 'QuotaExceededError')
      },
      removeItem: () => {
        throw new DOMException('denied', 'SecurityError')
      },
    })
    const store = useAuthStore()
    expect(store.accessToken).toBe('')

    vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'tok', refresh_token: 'ref', token_type: 'bearer' },
    })
    await expect(
      store.login('a@acme.com', 'secret123', 'acme'),
    ).resolves.toBeUndefined()
    expect(store.accessToken).toBe('tok')
    expect(() => store.logout()).not.toThrow()
  })

  it('works when localStorage global is undefined', async () => {
    vi.stubGlobal('localStorage', undefined)
    const store = useAuthStore()
    expect(store.accessToken).toBe('')
    vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'tok', refresh_token: 'ref', token_type: 'bearer' },
    })
    await store.login('a@acme.com', 'secret123', 'acme')
    expect(store.accessToken).toBe('tok')
    expect(() => store.logout()).not.toThrow()
  })
})
