/**
 * NavBar 组件测试：导航模式的登录态展示与 sessionStorage 同步。
 *
 * 为什么单独测：
 * - mode=home / mode=page 是两套完全不同的模板，最容易出现"首页看得到用户名、
 *   内页还是未登录"的错位；
 * - 详情页加购依赖 sessionStorage.userID，这里的同步一旦漏写，
 *   表现是"登录了却下不了单"，排查成本很高。
 *
 * 路由与工具函数都 mock 掉：本文件只验证组件自身行为，
 * 真实路由跳转由 Playwright E2E 负责。
 */
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import NavBar from '@/components/NavBar.vue'
import { createEmptyUser, fetchCurrentUser } from '@/utils/auth'

vi.mock('@/router', () => ({
  default: { currentRoute: { path: '/' }, push: vi.fn() },
}))

vi.mock('@/assets/js/script', () => ({
  myFunction: vi.fn(() => vi.fn()),
}))

vi.mock('@/utils/auth', async () => {
  const actual = await vi.importActual('@/utils/auth')
  return {
    ...actual,
    createEmptyUser: vi.fn(() => ({
      id: null, username: null, password: null, phone: null, age: null,
      address: null, img: null, status: 1, detailedAddress: null, power: 0, mail: null,
    })),
    fetchCurrentUser: vi.fn(),
  }
})

function factory(propsData = {}) {
  return mount(NavBar, {
    propsData,
    stubs: {
      LoginForm: true,
      RouterLink: { template: '<a><slot /></a>' },
      'el-image': true,
    },
    mocks: { $notify: { info: vi.fn() } },
  })
}

describe('NavBar', () => {
  beforeEach(() => {
    sessionStorage.clear()
    fetchCurrentUser.mockResolvedValue({ user: null, res: null })
  })

  it('未登录时内页显示"未登录"', async () => {
    const wrapper = factory({ mode: 'page' })
    await wrapper.vm.openCheck()
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('未登录')
    expect(sessionStorage.getItem('userID')).toBeNull()
  })

  it('恢复登录态后展示用户名并写入 sessionStorage.userID', async () => {
    fetchCurrentUser.mockResolvedValue({
      user: { ...createEmptyUser(), id: 34, username: '测试客户', img: null },
      res: { code: 20005 },
    })
    const wrapper = factory({ mode: 'page' })

    await wrapper.vm.openCheck()
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('测试客户')
    expect(sessionStorage.getItem('userID')).toBe('34')
  })

  it('首页模式会在登录成功后同步用户态', async () => {
    const wrapper = factory({ mode: 'home' })

    await wrapper.vm.onLoginSuccess({ id: 7, username: '新用户' })
    await wrapper.vm.$nextTick()

    expect(sessionStorage.getItem('userID')).toBe('7')
    expect(wrapper.vm.user.username).toBe('新用户')
  })
})
