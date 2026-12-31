import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, describe, it, expect, vi } from 'vitest'
import { apiClient } from '../../api/client'
import Login from '../Login.vue'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('Login', () => {
  it('renders email/password inputs and submits', async () => {
    const login = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(Login, { global: { provide: { login } } })
    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('form').trigger('submit')
    expect(login).toHaveBeenCalledWith('a@acme.com', 'secret123')
  })

  it('shows error message when login fails', async () => {
    const login = vi.fn().mockRejectedValue(new Error('邮箱或密码错误'))
    const wrapper = mount(Login, { global: { provide: { login } } })
    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('wrong')
    await wrapper.find('form').trigger('submit')
    // 等待 handleSubmit 异步完成后渲染错误提示
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toBe('邮箱或密码错误')
  })

  // 未注入 login 时回退到 auth store，由 store 调用后端登录接口
  it('falls back to auth store when no login is provided', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer' },
    })
    const wrapper = mount(Login, {
      global: { plugins: [pinia] },
    })

    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('input[name="tenant_slug"]').setValue('acme')
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(post).toHaveBeenCalledWith('/api/v1/auth/login', {
      email: 'a@acme.com',
      password: 'secret123',
      tenant_slug: 'acme',
    })
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })

  it('shows error when tenant_slug is blank on fallback login', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { access_token: 'a', refresh_token: 'r', token_type: 'bearer' },
    })
    const wrapper = mount(Login, {
      global: { plugins: [pinia] },
    })

    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(post).not.toHaveBeenCalled()
    expect(wrapper.find('[role="alert"]').text()).toBe('请输入租户标识')
  })

  it('passes trimmed tenant_slug to injected login when filled', async () => {
    const login = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(Login, { global: { provide: { login } } })
    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('input[name="tenant_slug"]').setValue('  acme  ')
    await wrapper.find('form').trigger('submit')
    expect(login).toHaveBeenCalledWith('a@acme.com', 'secret123', 'acme')
  })

  it('shows fallback message when login rejects with non-Error value', async () => {
    const login = vi.fn().mockRejectedValue('网络异常')
    const wrapper = mount(Login, { global: { provide: { login } } })
    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(wrapper.find('[role="alert"]').text()).toBe('登录失败')
  })

  it('prefers backend message from axios error response', async () => {
    const axiosError = Object.assign(new Error('Request failed with status code 401'), {
      isAxiosError: true,
      response: { data: { code: 'invalid_credentials', message: '邮箱或密码不正确' } },
    })
    const login = vi.fn().mockRejectedValue(axiosError)
    const wrapper = mount(Login, { global: { provide: { login } } })
    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(wrapper.find('[role="alert"]').text()).toBe('邮箱或密码不正确')
  })
})
