import { useEffect, useState } from 'react'
import { getImageConnections } from '../api/task'
import './image-connection-select.css'

function label(entry) {
  if (!entry) return ''
  return [entry.name, entry.model, !entry.has_api_key && '未配 Key'].filter(Boolean).join(' · ')
}

// This endpoint only supplies public summaries. Keep credentials out of local draft state.
export function ImageConnectionSelect({ value, onChange, disabled, current, refreshKey }) {
  const [catalog, setCatalog] = useState(null)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let live = true
    getImageConnections().then(result => {
      if (!live) return
      setCatalog(result)
      setFailed(false)
    }).catch(() => { if (live) setFailed(true) })
    return () => { live = false }
  }, [refreshKey, retry])

  const choices = catalog?.connections || []
  const selected = choices.find(item => item.id === (value || catalog?.default_connection_id))
  const missing = Boolean(catalog && value && !selected)
  const changed = current && selected && current.id === selected.id && (
    selected.endpoint_id !== current.endpoint_id || selected.provider !== current.provider
    || selected.model !== current.model || selected.size !== current.size
  )

  return <div className="image-selection">
    <label>
      <span>生图连接</span>
      <select aria-label="生图连接" value={value || ''} onChange={event => onChange(event.target.value)}
        disabled={disabled || !choices.length || failed}>
        {!current && <option value="">默认{!value && selected ? ` · ${label(selected)}` : '（创建时确定）'}</option>}
        {value && !selected && <option value={value} disabled>{missing ? '原连接已删除，请重新选择' : '读取中…'}</option>}
        {choices.map((item, index) => <option key={item.id} value={item.id}>{index + 1}. {label(item)}</option>)}
      </select>
    </label>
    {failed ? <small role="alert">连接列表加载失败。<button type="button" onClick={() => setRetry(n => n + 1)}>重试</button></small>
      : missing ? <small role="alert">原连接已删除，请选择其他连接。</small>
        : changed && <small>此连接已更新。确认切换后，项目才会使用新设置。</small>}
    {current && <small>项目已选 {current.name} · {current.model} · {current.size === 'auto' ? '自动尺寸' : current.size}</small>}
    {current && !missing && !failed && selected && (changed || current.id !== selected.id) &&
      <button type="button" className="button button-secondary" disabled={disabled}
        onClick={() => onChange(selected.id, true)}>确认切换生图连接</button>}
  </div>
}

export function ProjectImageConnection({ selection, disabled, onSave, refreshKey }) {
  const [pending, setPending] = useState(null)
  const choose = async (id, apply) => {
    if (!apply) return setPending(id)
    if (await onSave({ generation_options: { image_connection_id: id } })) setPending(null)
  }
  return <section className="workspace-setting-section">
    <div className="workspace-setting-heading"><strong>图片模型</strong><span>仅影响后续生图，保留已有素材</span></div>
    <ImageConnectionSelect current={selection} disabled={disabled}
      value={pending ?? selection?.id} onChange={choose} refreshKey={refreshKey} />
    {!selection && (pending
      ? <button type="button" className="button button-secondary" disabled={disabled}
          onClick={() => choose(pending, true)}>确认切换生图连接</button>
      : <small>旧项目沿用当前默认连接。可在这里指定固定连接。</small>)}
  </section>
}
