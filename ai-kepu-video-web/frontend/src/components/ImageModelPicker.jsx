import { useEffect, useRef, useState } from 'react'
import { LoaderCircle, RefreshCw } from 'lucide-react'
import { fetchImageModels } from '../api/task'
import { imageKeyReady, validateImageAddress } from '../lib/imageConnections'
import { CatalogPicker } from './CatalogPicker'

const ERROR_MESSAGES = {
  400: '请检查生图地址和 API Key。',
  401: '认证失败，请检查 API Key。',
  403: '当前账号没有查看目录的权限，可手动输入模型 ID。',
  404: '此渠道未提供可用的模型目录，请手动输入模型 ID。',
  409: '配置已被修改，请重置后再拉取。',
  429: '拉取过于频繁，请稍后再试。',
}

function imageGroups(preset, result) {
  const seen = new Set()
  const choices = (key, label, models = []) => {
    const items = []
    for (const model of models) {
      const id = typeof model === 'string' ? model : model?.id
      if (!id || seen.has(id)) continue
      seen.add(id)
      items.push({ id, label: model.label || id, optionKey: id })
    }
    return { key, label, items }
  }
  return [
    choices('channel', '渠道生图模型', result?.models),
    choices('uncertain', '渠道未标注类型，请确认支持生图', result?.unverified_models),
    choices('local', '内置推荐', preset?.models || [preset?.model]),
  ]
}

function summary(result) {
  const count = result.models?.length || 0
  const unknown = result.unverified_models?.length || 0
  const message = count ? `找到 ${count} 个生图模型` : unknown
    ? '渠道未标明生图能力，可自行选择或手动输入模型 ID'
    : '未找到生图模型，可选择内置推荐或手动输入模型 ID'
  return result.truncated ? message + '，仅显示部分结果' : message
}

export function ImageModelPicker({ entry, saved, preset, revision, onChange }) {
  const { id, provider, api_url, api_key, clear_api_key } = entry
  const request = useRef(null)
  const picker = useRef(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const blocked = validateImageAddress(api_url)
    || (!imageKeyReady(entry, saved) && '请先输入生图 API Key')
    || (!api_key?.trim() && !revision && '请先重新加载已保存的连接')

  useEffect(() => {
    setResult(null)
    setError('')
    setLoading(false)
    return () => request.current?.abort()
  }, [id, provider, api_url, api_key, clear_api_key, revision])

  const pull = async event => {
    if (blocked || loading) return
    const button = event.currentTarget
    const controller = new AbortController()
    request.current = controller
    setLoading(true)
    setError('')
    try {
      const data = await fetchImageModels({
        connection_id: id, provider, api_url: api_url.trim(), revision,
        ...(api_key?.trim() ? { api_key: api_key.trim() } : {}),
      }, controller.signal)
      if (controller.signal.aborted) return
      setResult(data)
      const hasChoices = data.models?.length || data.unverified_models?.length
      if (hasChoices && (document.activeElement === button || document.activeElement === document.body)) {
        picker.current?.show()
      }
    } catch (failure) {
      if (controller.signal.aborted) return
      setError(ERROR_MESSAGES[failure?.response?.status] || '拉取失败，请检查地址或手动输入模型 ID。')
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  return <div className="settings-field image-model-picker">
    <span>模型名称</span>
    <div className="settings-model-row">
      <CatalogPicker
        ref={picker}
        label="模型名称"
        placeholder="选择或输入模型 ID"
        value={entry.model}
        selectedKey={entry.model}
        groups={imageGroups(preset, result)}
        onInput={onChange}
        onSelect={item => onChange(item.id)}
      />
      <button type="button" className="button button-secondary model-fetch" onClick={pull}
        disabled={loading || Boolean(blocked)} aria-label="拉取模型"
        title={blocked || '只读取模型目录，不生成图片'}>
        {loading ? <LoaderCircle className="spin" size={15} aria-hidden="true" /> : <RefreshCw size={15} aria-hidden="true" />}
        {loading ? '拉取中…' : '拉取模型'}
      </button>
    </div>
    {error ? <small className="settings-sync-status is-error" role="alert">{error}</small>
      : <small role="status">{result ? summary(result) : '可手动输入模型 ID，拉取列表不会生成图片。'}</small>}
  </div>
}
