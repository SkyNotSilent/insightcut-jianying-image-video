import { useId, useLayoutEffect, useRef, useState } from 'react'
import { Check, Plus, Save, Trash2 } from 'lucide-react'
import { ConfirmDialog } from './Modal'
import { ImageModelPicker } from './ImageModelPicker'
import { ProviderIcon } from './ProviderIcon'
import { ImageConnectionTrial } from './ImageConnectionTrial'
import {
  changedImageEndpoint,
  FALLBACK_IMAGE_PROVIDERS,
  normalizeImageConfig,
} from '../lib/imageConnections'
import './image-connections.css'

function presetFields(provider) {
  return {
    provider: provider.id,
    model: provider.model || '',
    api_url: provider.api_url || '',
    api_key: '',
    size: 'auto',
  }
}

export function ImageConnectionSettings({
  image, savedImage, providers, revision, saving, issue, selectedId, onSelect, onChange, onSave,
}) {
  const listId = useId()
  const list = useRef(null)
  const [deleting, setDeleting] = useState(false)
  const { connections, default_connection_id: defaultId } = image
  const editing = connections.find(item => item.id === selectedId)
    || connections.find(item => item.id === defaultId)
  const saved = savedImage.connections.find(item => item.id === editing.id)
  const catalogue = providers?.length ? providers : FALLBACK_IMAGE_PROVIDERS
  const preset = catalogue.find(item => item.id === editing.provider)
  const sizes = [...new Set(['auto', ...(preset?.sizes || []), editing.size].filter(Boolean))]
  const isDefault = editing.id === defaultId
  useLayoutEffect(() => {
    const container = list.current
    const reveal = () => {
      const selected = container.querySelector('[aria-pressed="true"]')
      if (!selected) return
      const offset = selected.getBoundingClientRect().left - container.getBoundingClientRect().left
      if (offset < 0 || offset + selected.offsetWidth > container.clientWidth) {
        container.scrollLeft += offset - 2
      }
    }
    reveal()
    window.addEventListener('resize', reveal)
    return () => window.removeEventListener('resize', reveal)
  }, [editing.id])
  const endpointChanged = changedImageEndpoint(editing, saved)
  const keyState = editing.clear_api_key
    ? '保存后移除原 Key'
    : editing.api_key?.trim()
      ? '已输入，待保存'
      : endpointChanged
        ? '请重新输入 Key'
        : editing.has_api_key ? '已保存，留空保留' : '待填写'

  const update = (entries, nextDefaultId = defaultId) => {
    onChange(normalizeImageConfig({ connections: entries, default_connection_id: nextDefaultId }))
  }
  const patch = fields => update(connections.map(item =>
    item.id === editing.id ? { ...item, ...fields } : item
  ))

  const add = () => {
    const provider = preset || catalogue[0]
    const id = crypto.randomUUID()
    const name = provider.name + ' ' + (connections.length + 1)
    update([...connections, { id, name, ...presetFields(provider) }])
    onSelect(id)
  }
  const remove = () => {
    const remaining = connections.filter(item => item.id !== editing.id)
    const next = isDefault ? remaining[0].id : defaultId
    update(remaining, next)
    onSelect(next)
    setDeleting(false)
  }
  const selectProvider = id => {
    const next = catalogue.find(item => item.id === id)
    const suffix = ' ' + (connections.findIndex(item => item.id === editing.id) + 1)
    const name = editing.name === preset?.name || editing.name === preset?.name + suffix
      ? next.name + suffix : editing.name
    patch({ ...presetFields(next), name, clear_api_key: false })
  }

  return (
    <fieldset className="image-connections" aria-label="生图连接" disabled={saving}>
      <div className="image-connection-bar">
        <div className="image-connection-list" ref={list}>
          {connections.map((item, index) => (
            <button
              type="button"
              key={item.id}
              aria-label={`编辑生图连接 ${index + 1} · ${item.name} · ${item.model}${item.id === defaultId ? ' · 默认' : ''}`}
              aria-pressed={editing.id === item.id}
              onClick={() => onSelect(item.id)}
            >
              <ProviderIcon id={item.provider} />
              <span>
                <strong>{item.name || '未命名连接'}</strong>
                {item.id === defaultId && <b>默认</b>}
              </span>
              <small title={item.model}>{item.model || '待填写模型'}</small>
            </button>
          ))}
        </div>
        <button className="image-add" type="button" onClick={add} aria-label="新增连接">
          <Plus size={16} aria-hidden="true" />新增连接
        </button>
      </div>

      <div className="image-connection-toolbar image-connection-tools">
        <strong>{isDefault ? '当前为新项目默认连接' : '此连接仅用于手动选择的项目'}</strong>
        <span>
          {!isDefault && (
            <button className="button button-secondary" type="button" onClick={() => update(connections, editing.id)}>
              <Check size={15} aria-hidden="true" />设为新项目默认
            </button>
          )}
          <button
            type="button"
            className="button button-secondary image-connection-delete"
            onClick={() => setDeleting(true)}
            disabled={connections.length === 1}
            title={connections.length === 1 ? '至少保留一个连接' : undefined}
          >
            <Trash2 size={15} aria-hidden="true" />删除连接
          </button>
        </span>
      </div>

      <label className="settings-field">
        <span>连接名称</span>
        <input value={editing.name} maxLength={64} onChange={event => patch({ name: event.target.value })} placeholder="例如 个人账号、工作室" />
      </label>
      <label className="settings-field">
        <span>生图服务商</span>
        <select value={editing.provider} onChange={event => selectProvider(event.target.value)}>
          {!preset && <option value={editing.provider}>{editing.provider}</option>}
          {catalogue.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>

      <div className="settings-field is-wide">
        <label htmlFor={listId + '-url'}>API 地址</label>
        <input
          id={listId + '-url'}
          type="url"
          autoComplete="off"
          spellCheck={false}
          value={editing.api_url}
          onChange={event => patch({ api_url: event.target.value, api_key: '' })}
          placeholder="https://api.example.com/v1/images/generations"
          aria-describedby={listId + '-hint'}
        />
        <small id={listId + '-hint'}>{preset?.hint || '请使用不含密钥的服务商 API 地址。'}</small>
      </div>

      <div className="settings-field is-wide">
        <div className="image-connection-toolbar">
          <label htmlFor={listId + '-key'}>生图 API Key</label>
          <small id={listId + '-status'} aria-live="polite">{keyState}</small>
        </div>
        <input
          id={listId + '-key'}
          key={editing.id}
          type="password"
          autoComplete="new-password"
          value={editing.api_key || ''}
          disabled={editing.clear_api_key}
          aria-describedby={listId + '-status'}
          placeholder={editing.has_api_key && !endpointChanged ? '输入新 Key 可替换已保存的 Key' : '输入此连接专用的 Key'}
          onChange={event => patch({ api_key: event.target.value })}
        />
        {editing.has_api_key && (
          <label className="image-key-clear">
            <input
              type="checkbox"
              checked={Boolean(editing.clear_api_key)}
              onChange={event => patch({ clear_api_key: event.target.checked, api_key: '' })}
            />
            保存时清除原 Key
          </label>
        )}
      </div>

      <ImageModelPicker key={'models-' + editing.id} entry={editing} saved={saved} preset={preset}
        revision={revision} onChange={model => patch({ model })} />
      <label className="settings-field">
        <span>图片尺寸</span>
        <select value={editing.size} onChange={event => patch({ size: event.target.value })}>
          {sizes.map(size => <option key={size} value={size}>{size === 'auto' ? '自动匹配画幅' : size}</option>)}
        </select>
      </label>

      {issue && <p className="image-connection-error" role="alert">{issue}</p>}
      <div className="settings-section-actions image-connection-save">
        <span>{image !== savedImage ? '生图设置有未保存的修改' : '应用到此设备上的生图连接'}</span>
        <button type="button" className="button button-secondary" onClick={onSave}>
          <Save size={15} aria-hidden="true" />保存生图配置
        </button>
      </div>
      <ImageConnectionTrial
        key={editing.id}
        connection={editing}
        disabled={saving || editing !== saved}
        revision={revision}
      />
      <ConfirmDialog
        open={deleting}
        title="删除生图连接"
        message={`保存后将移除“${editing.name}”及其密钥。使用此连接的旧项目需要重新选择连接才能继续生图。${isDefault ? '将改用剩余列表的首个连接作为新项目默认。' : ''}`}
        confirmLabel="确认删除"
        danger
        onConfirm={remove}
        onClose={() => setDeleting(false)}
      />
    </fieldset>
  )
}
