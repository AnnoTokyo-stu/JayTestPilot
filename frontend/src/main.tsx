import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router-dom'
import { router } from './app/router'
import { ToastProvider } from './components/Toast'
import { applyTheme, useUi } from './app/store'
import './styles/base.css'
import './styles/shell.css'
import './styles/overview.css'

// 与 index.html 的首帧脚本保持一致，并在 store 初始化后对齐一次。
applyTheme(useUi.getState().theme)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 10_000,
    },
  },
})

const rootEl = document.getElementById('root')
if (!rootEl) throw new Error('缺少 #root 挂载节点')

createRoot(rootEl).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
)
