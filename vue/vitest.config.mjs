import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue2'

/**
 * 前端单测配置（Vitest + jsdom）。
 *
 * 两层分工：
 * 1. src/utils 与 src/config：纯逻辑（token 生命周期、登录态缓存、URL 归一化），
 *    出错极其隐蔽——缓存没失效会让被禁用的账号还能用 5 分钟，
 *    baseUrl 少了 /api 会让全站接口 404（这个坑真踩过）。
 * 2. src/components 的交互逻辑（表单校验、倒计时、登录/注册提交）：
 *    这类逻辑"渲染得出来但点下去不对"，只靠 E2E 定位成本高；
 *    组件测试能在毫秒级把每个校验分支钉死。
 *
 * 仍然不用组件测试替代 E2E：真实路由跳转、样式、跨页流程由 Playwright 负责，
 * 覆盖率口径也只统计 utils/config，不让组件测试去稀释阈值。
 */
export default defineConfig({
  plugins: [vue()],
  resolve: {
    // 源码里的 SFC 引用不带 .vue 后缀（vue-cli 默认支持），Vitest 需要显式声明
    extensions: ['.mjs', '.js', '.json', '.vue'],
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.spec.js'],
    // 每个用例前重置 mock，避免调用记录互相污染
    restoreMocks: true,
    coverage: {
      provider: 'v8',
      include: ['src/utils/**', 'src/config/**'],
      reporter: ['text', 'json-summary'],
      thresholds: {
        lines: 90,
        functions: 90,
        statements: 90,
        branches: 80,
      },
    },
  },
})
