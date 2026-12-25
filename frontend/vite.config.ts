import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发期通过 Vite 代理访问后端，组件内只使用相对路径 `/api/v1/...`，
// 不在前端代码里拼接后端主机地址（V1.0 §4.6）。
// 后端按 README 发布在 127.0.0.1:8000，用户入口只绑定本机回环。
const API_TARGET = 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      // Keep the Dashboard's /api/* pages on the SPA, including direct navigation.
      '^/api/v1(?:[/?]|$)': { target: API_TARGET, changeOrigin: true },
      '/openapi.json': { target: API_TARGET, changeOrigin: true },
      '/healthz': { target: API_TARGET, changeOrigin: true },
      '/readyz': { target: API_TARGET, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
})
