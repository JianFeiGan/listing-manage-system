import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      // 开发环境将 /api 转发到 gateway（http://localhost:8000）
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
    },
  },
  test: {
    environment: 'jsdom',
    coverage: {
      provider: 'v8',
      // 统计真实业务代码：api、stores、router、views；排除测试与纯启动入口（main.ts / App.vue）
      include: [
        'src/api/**/*.ts',
        'src/stores/**/*.ts',
        'src/router/**/*.ts',
        'src/views/**/*.vue',
      ],
      exclude: ['src/**/__tests__/**'],
      reporter: ['text'],
      thresholds: { lines: 80, functions: 80, branches: 80, statements: 80 },
    },
  },
})
