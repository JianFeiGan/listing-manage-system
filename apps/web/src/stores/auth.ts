import { defineStore } from 'pinia'
import { apiClient, type LoginResponse } from '../api/client'

const ACCESS_TOKEN_KEY = 'lms_access_token'
const REFRESH_TOKEN_KEY = 'lms_refresh_token'

function readStorage(key: string): string {
  try {
    // 非浏览器环境（如未来 SSR）下 localStorage 不存在
    return typeof localStorage !== 'undefined' ? (localStorage.getItem(key) ?? '') : ''
  } catch {
    // 隐私模式等禁用存储场景（SecurityError）下降级为内存态，不影响初始化
    return ''
  }
}

function writeStorage(key: string, value: string): void {
  if (typeof localStorage === 'undefined') return
  try {
    if (value) {
      localStorage.setItem(key, value)
    } else {
      localStorage.removeItem(key)
    }
  } catch {
    // QuotaExceededError / SecurityError 不阻断登录或登出
  }
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    accessToken: readStorage(ACCESS_TOKEN_KEY),
    refreshToken: readStorage(REFRESH_TOKEN_KEY),
  }),
  actions: {
    // 登录必须提供租户标识（tenant_slug）：缺失时直接拒绝，避免静默登录到错误租户
    async login(
      email: string,
      password: string,
      tenantSlug?: string,
    ): Promise<void> {
      const slug = (tenantSlug ?? '').trim()
      if (!slug) {
        throw new Error('请输入租户标识')
      }
      const { data } = await apiClient.post<LoginResponse>('/api/v1/auth/login', {
        email,
        password,
        tenant_slug: slug,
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
