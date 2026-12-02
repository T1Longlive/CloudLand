/**
 * LoginForm 组件测试：把"页面点得通但校验/状态不对"的问题挡在 E2E 之前。
 *
 * 为什么值得测：
 * - 登录/注册的校验分支有十几条（手机号、密码、年龄、QQ 邮箱、地址长度……），
 *   E2E 只能覆盖其中一两条，剩下的靠人点根本点不全；
 * - 验证码倒计时是典型的定时器状态机，写错一位（59/60、未清理 interval）
 *   只会在真实使用中表现为"按钮永远点不动"。
 *
 * 边界：这里只验证组件自身逻辑；真实登录接口链路由接口测试（pytest）负责，
 * 路由跳转与跨页流程由 Playwright 负责。
 */
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import LoginForm from '@/components/LoginForm.vue'
import axiosInstance from '@/request/axiosInstance'

vi.mock('@/request/axiosInstance', () => ({
  default: { post: vi.fn() },
}))

const notify = Object.assign(vi.fn(), { info: vi.fn(), success: vi.fn() })
const message = { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() }

function factory(propsData = {}) {
  return mount(LoginForm, {
    propsData: { frond: true, ...propsData },
    stubs: { 'el-cascader': true, 'el-image': true },
    mocks: { $notify: notify, $message: message },
  })
}

describe('LoginForm', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('open() 打开弹窗并重置为空用户', () => {
    const wrapper = factory()
    wrapper.vm.user.phone = '19900000001'

    wrapper.vm.open()

    expect(wrapper.vm.loginVisible).toBe(true)
    expect(wrapper.vm.user.phone).toBeNull()
    expect(wrapper.find('[data-testid="login-form"]').exists()).toBe(true)
  })

  it('手机号为空或格式错误时拦截并提示', () => {
    const wrapper = factory()

    expect(wrapper.vm.validatePhone()).toBe(false)
    expect(notify.info).toHaveBeenCalledWith(expect.objectContaining({ message: '请填写手机号!' }))

    wrapper.vm.user.phone = '12345'
    expect(wrapper.vm.validatePhone()).toBe(false)
    expect(notify.info).toHaveBeenLastCalledWith(expect.objectContaining({ message: '手机号格式有误!' }))

    wrapper.vm.user.phone = '19900000001'
    expect(wrapper.vm.validatePhone()).toBe(true)
  })

  it('密码过短或含空格时拦截', () => {
    const wrapper = factory()

    wrapper.vm.user.password = '123'
    expect(wrapper.vm.validatePassword()).toBe(false)

    wrapper.vm.user.password = 'abc 123456'
    expect(wrapper.vm.validatePassword()).toBe(false)

    wrapper.vm.user.password = 'Test@123456'
    expect(wrapper.vm.validatePassword()).toBe(true)
  })

  it('注册校验覆盖邮箱/地址等关键分支', () => {
    const wrapper = factory()
    Object.assign(wrapper.vm.user, {
      username: '测试用户',
      age: '20',
      mail: 'bad@example.com',
      detailedAddress: '某省某市某区某路1号',
    })
    wrapper.vm.selectedOptions = ['510000', '510100', '510101']

    expect(wrapper.vm.validateRegisterFields()).toBe(false)
    expect(notify.info).toHaveBeenLastCalledWith(expect.objectContaining({ message: '邮箱填写有误!' }))

    wrapper.vm.user.mail = '123456@qq.com'
    expect(wrapper.vm.validateRegisterFields()).toBe(true)

    wrapper.vm.user.detailedAddress = '短'
    expect(wrapper.vm.validateRegisterFields()).toBe(false)
  })

  it('验证码必须是 6 位', () => {
    const wrapper = factory()

    expect(wrapper.vm.validateCode()).toBe(false)

    wrapper.vm.code = '12345'
    expect(wrapper.vm.validateCode()).toBe(false)

    wrapper.vm.code = '123456'
    expect(wrapper.vm.validateCode()).toBe(true)
  })

  it('登录成功：发送 login-success 事件并关闭弹窗', async () => {
    axiosInstance.post.mockResolvedValue({
      data: { code: 20005, msg: 'jwt', data: { id: 1, username: '张三' } },
    })
    const wrapper = factory()
    wrapper.vm.loginVisible = true
    Object.assign(wrapper.vm.user, { phone: '19900000001', password: 'Test@123456' })
    wrapper.vm.code = '123456'

    await wrapper.vm.LoginUp()

    expect(axiosInstance.post).toHaveBeenCalledWith(
      '/user/login',
      expect.objectContaining({ phone: '19900000001' }),
      expect.objectContaining({ headers: expect.objectContaining({ code: '123456', frond: 'true' }) }),
    )
    expect(wrapper.emitted('login-success')).toBeTruthy()
    expect(wrapper.emitted('login-success')[0][0]).toMatchObject({ username: '张三' })
    expect(wrapper.vm.loginVisible).toBe(false)
    expect(wrapper.vm.code).toBeNull()
  })

  it('登录失败：提示后端错误且不清空手机号', async () => {
    axiosInstance.post.mockResolvedValue({
      data: { code: 30003, msg: '验证码错误', data: null },
    })
    const wrapper = factory()
    wrapper.vm.loginVisible = true
    Object.assign(wrapper.vm.user, { phone: '19900000001', password: 'Test@123456' })
    wrapper.vm.code = '000001'

    await wrapper.vm.LoginUp()

    expect(wrapper.emitted('login-success')).toBeFalsy()
    expect(notify.info).toHaveBeenCalledWith(expect.objectContaining({ message: '验证码错误!' }))
    expect(wrapper.vm.code).toBeNull()
    expect(wrapper.vm.user.phone).toBe('19900000001')
  })

  it('发码成功进入 59 秒倒计时，结束后恢复可点', async () => {
    vi.useFakeTimers()
    axiosInstance.post.mockResolvedValue({ data: { code: 30001, msg: 'ok' } })
    const wrapper = factory()
    Object.assign(wrapper.vm.user, { phone: '19900000001', password: 'Test@123456' })

    await wrapper.vm.sendCode()

    expect(axiosInstance.post).toHaveBeenCalledWith('/user/code', expect.any(Object))
    expect(wrapper.vm.isCounting).toBe(true)
    expect(wrapper.vm.buttonLabel).toBe('59 秒后重试')

    vi.advanceTimersByTime(1000)
    expect(wrapper.vm.buttonLabel).toBe('58 秒后重试')

    vi.advanceTimersByTime(60_000)
    expect(wrapper.vm.isCounting).toBe(false)
    expect(wrapper.vm.buttonLabel).toBe('发送验证码')
  })

  it('发码失败：倒计时立即复位，避免按钮卡死', async () => {
    axiosInstance.post.mockResolvedValue({ data: { code: 30002, msg: '发送失败' } })
    const wrapper = factory()
    Object.assign(wrapper.vm.user, { phone: '19900000001', password: 'Test@123456' })

    await wrapper.vm.sendCode()

    expect(message.error).toHaveBeenCalled()
    expect(wrapper.vm.isCounting).toBe(false)
    expect(wrapper.vm.buttonLabel).toBe('发送验证码')
  })
})
