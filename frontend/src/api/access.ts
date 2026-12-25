import { useQuery } from '@tanstack/react-query'
import { useUi } from '../app/store'
import { request } from './client'

type AccessRole = 'admin' | 'operator' | 'reviewer' | 'viewer'

type AccessSession = {
  mode: 'local' | 'token' | 'enterprise'
  authenticated: boolean
  actor: string | null
  role: AccessRole | null
  project_roles?: Record<string, AccessRole>
  oidc?: boolean
}

export interface Organization {
  id: string
  name: string
  role: 'admin' | 'member'
}

export function useAccessSession() {
  const projectId = useUi((state) => state.projectId)
  return useQuery({
    queryKey: ['access-session'],
    queryFn: () => request<AccessSession>('/access/session'),
    retry: false,
    select: (session) => session.mode === 'enterprise' && projectId
      ? { ...session, role: session.project_roles?.[projectId] ?? null }
      : session,
  })
}

export function useOrganizations(enabled: boolean) {
  return useQuery({
    queryKey: ['enterprise-organizations'],
    queryFn: () => request<{ items: Organization[] }>('/enterprise/organizations'),
    enabled,
  })
}

export function signIn(token: string) {
  return request<void>('/access/session', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + token },
  })
}

export function signOut() {
  return request<void>('/access/session', { method: 'DELETE' })
}
