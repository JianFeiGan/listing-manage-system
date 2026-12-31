import { mount } from '@vue/test-utils'
import { describe, it, expect, vi } from 'vitest'
import Login from '../Login.vue'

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
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(wrapper.find('[role="alert"]').text()).toBe('邮箱或密码错误')
  })
})
