import { useEffect, useRef, useState } from 'react'
import { LoaderCircle, Image } from 'lucide-react'
import { trialImageConnection } from '../api/task'
import './image-connection-trial.css'

export function ImageConnectionTrial({ connection, revision, disabled }) {
  const [job, setJob] = useState(null)
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const busy = job?.busy
  const ready = !disabled && connection.has_api_key && Boolean(revision)
  const result = job?.id === connection.id && job?.revision === revision && ready ? job : null
  const src = result?.src
  useEffect(() => () => { if (job?.src) URL.revokeObjectURL(job.src) }, [job])

  const run = async () => {
    if (!ready || busy || !window.confirm(
      `使用「${connection.name}」的 ${connection.model} 生成一张测试图？\n将向已保存的服务商发送示例提示词，可能产生费用。不会自动重试。`
    )) return
    const meta = { id: connection.id, revision }
    setJob({ ...meta, busy: true })
    try {
      const blob = await trialImageConnection(connection.id, revision)
      if (!mounted.current) return
      if (!blob?.type?.startsWith('image/')) throw new Error()
      setJob({ ...meta, src: URL.createObjectURL(blob) })
    } catch (error) {
      const status = error?.response?.status
      const message = status === 409 ? '连接已更改，请重新加载设置后再试。'
        : status === 400 ? '请先检查生图连接的地址、模型和密钥。'
          : status === 429 ? '服务商限流，请稍后再试。'
            : status === 403 ? '认证失败，请检查 API Key 和模型权限。'
              : '未收到有效图片，请检查模型和账户状态。再次尝试前请确认服务商的扣费记录。'
      setJob({ ...meta, message })
    }
  }

  return <div className="image-connection-trial">
    <button type="button" className="button button-secondary" disabled={!ready || busy} onClick={run}>
      {busy ? <LoaderCircle aria-hidden="true" size={15} className="spin" /> : <Image aria-hidden="true" size={15} />}
      {busy ? '正在试生成…' : '试生成一张'}
    </button>
    <small>{ready ? '使用示例提示词，可能产生费用。' : '保存带有 API Key 的连接后可试生成。'}</small>
    {result?.message && <p role="alert">{result.message}</p>}
    {src && <figure><img src={src} alt={`${connection.name} 试生成的图片`} />
      <figcaption role="status">已收到图片 · {connection.model} · 仅本次预览</figcaption></figure>}
  </div>
}
