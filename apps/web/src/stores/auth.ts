import { defineStore } from 'pinia'
import { apiClient, type LoginResponse } from '../api/client'

const ACCESS_TOKEN_KEY = 'lms_access_token'
const REFRESH_TOKEN_KEY = 'lms_refresh_token'

function readStorage(key: string): string {
  // 非浏览器环境（如未来 SSR）下 localStorage 不存在
  return typeof localStorage !== 'undefined' ? (localStorage.getItem(key) ?? '') : ''
}

function writeStorage(key: string, value: string): void {
  if (typeof localStorage === 'undefined') return
  if (value) {
    localStorage.setItem(key, value)
  } else {
    localStorage.removeItem(key)
  }
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    accessToken: readStorage(ACCESS_TOKEN_KEY),
    refreshToken: readStorage(REFRESH_TOKEN_KEY),
  }),
  actions: {
    // 登录：tenant_slug 由后续里程碑的租户选择提供，当前默认 'default'
    async login(
      email: string,
      password: string,
      tenantSlug = 'default',
    ): Promise<void> {
      const { data } = await apiClient.post<LoginResponse>('/api/v1/auth/login', {
        email,
        password,
        tenant_slug: tenantSlug,
      })
      this.accessToken = data.access_token
      this.refreshToken = data.refresh_token
      writeStorage(ACCESS_TOKEN_KEY, this.accessToken)
      writeStorage(REFRESH_TOKEN_KEY, this.refreshToken)
    },
    logout(): void {
      this.accessToken = ''
      this.refreshToken = ''
      writeStorage(ACCESS_TOKEN_KEY, '')
      writeStorage(REFRESH_TOKEN_KEY, '')
    },
  },
})
