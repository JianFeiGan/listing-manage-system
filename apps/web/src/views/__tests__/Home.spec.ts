import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { describe, expect, it } from 'vitest'
import { useAuthStore } from '../../stores/auth'
import Home from '../Home.vue'

const globalConfig = {
  stubs: { RouterLink: { template: '<a><slot /></a>' } },
}

describe('Home', () => {
  it('renders placeholder text and login link when not authenticated', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(Home, { global: { ...globalConfig, plugins: [pinia] } })

    expect(wrapper.text()).toContain('跨境多平台商品管理系统')
    expect(wrapper.text()).toContain('尚未登录')
    expect(wrapper.text()).toContain('登录')
  })

  it('shows logged-in text when access token exists', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().accessToken = 'access-1'
    const wrapper = mount(Home, { global: { ...globalConfig, plugins: [pinia] } })

    expect(wrapper.text()).toContain('已登录')
    expect(wrapper.text()).not.toContain('尚未登录')
  })
})
