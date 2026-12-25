import { useMutation } from '@tanstack/react-query'
import { signIn, signOut, useAccessSession } from '../api/access'
import { Field } from './Form'
import { Card } from './Primitives'
import { ErrorState, LoadingState } from './States'

const ROLE_NAMES = { admin: '管理员', operator: '执行者', reviewer: '审核人', viewer: '只读' }

export function AccessPanel() {
  const session = useAccessSession()
  const incoming = useMutation({
    mutationFn: signIn,
    onSuccess: () => window.location.reload(),
  })
  const outgoing = useMutation({
    mutationFn: signOut,
    onSuccess: () => window.location.reload(),
  })
  if (session.isPending) return <LoadingState label="正在读取访问状态…" />
  if (session.isError) return <ErrorState error={session.error} onRetry={() => void session.refetch()} />
  const { mode, authenticated, actor, role } = session.data
  if (mode === 'local') return <Card title="平台访问"><p className="small">本机单用户模式</p></Card>
  if (authenticated) return (
    <Card title="当前会话">
      <div className="stack">
        <p className="small soft-wrap">{actor}{role ? ` · ${ROLE_NAMES[role]}` : ''}</p>
        <div><button type="button" className="btn" disabled={outgoing.isPending}
          onClick={() => outgoing.mutate()}>退出会话</button></div>
        {outgoing.error && <ErrorState error={outgoing.error} />}
      </div>
    </Card>
  )
  return (
    <Card title="登录 JayTestPilot">
      {session.data.oidc && <p><a className="btn btn--primary" href="/api/v1/access/oidc/start">企业单点登录</a></p>}
      <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        const secret = new FormData(event.currentTarget).get('access')
        event.currentTarget.reset()
        if (typeof secret === 'string') incoming.mutate(secret.trim())
      }}>
        <Field label="访问令牌" required>
          {(id) => <input id={id} name="access" type="password" autoComplete="off"
            className="input" required minLength={32} maxLength={512} />}
        </Field>
        <div><button className="btn btn--primary" disabled={incoming.isPending}>登录</button></div>
        {incoming.error && <ErrorState error={incoming.error} />}
      </form>
    </Card>
  )
}
