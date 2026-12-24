import { useId, useRef } from 'react'
import { LoaderCircle, RefreshCw } from 'lucide-react'
import { ModelCombobox } from './ModelCombobox'
import { ProviderCombobox } from './ProviderCombobox'
import { providerDraftKey } from '../lib/llmProviderCatalog'

export function LlmProviderSettings({
  value: llm, providers = [], models = [], syncState, onChange, onProviderChange, onSync,
}) {
  const fieldId = useId()
  const picker = useRef(null)
  const provider = providers.find(item => item.id === llm.provider) || providers[0] || {}
  const custom = provider.id === 'custom'
  const fields = (provider.credential_fields || []).filter(field => field.id !== 'model')
  const needsUrl = custom || fields.some(field => field.id === 'base_url')
  const credentials = fields.filter(field => field.id !== 'base_url')
  const endpoints = provider.endpoint_options || []
  const address = llm.base_url || (custom || endpoints.length ? '' : provider.default_base_url || '')
  const sites = endpoints.length ? endpoints.map(endpoint => endpoint.url)
    : [provider.preset_base_url || (provider.id === 'deepseek' && provider.default_base_url)].filter(Boolean)
  const unknownSite = !custom && sites.length > 0 && address
    && !sites.includes(address.trim().replace(/\/+$/, ''))
  const fixAnthropic = custom && llm.protocol === 'anthropic' && /\/v1(?:\/messages|\/models)?\/?$/.test(address)
  const loading = syncState.status === 'loading'
  const missingKey = credentials.some(field => field.id === 'api_key' && field.required !== false) && !llm.api_key?.trim()
  const needsSite = unknownSite || (!address.trim() && (needsUrl || provider.preset_base_url))
  const selected = providerDraftKey(provider.id, llm.protocol)
  const changeUrl = base_url => onChange({ ...llm, base_url, api_key: '' })
  const changeCredential = (id, next) => {
    if (id === 'api_key') onChange({ ...llm, api_key: next })
    else onChange({ ...llm, provider_options: { ...llm.provider_options, [id]: next } })
  }
  const pull = async event => {
    const button = event.currentTarget
    if (await onSync() && (document.activeElement === button || document.activeElement === document.body)) {
      picker.current?.show()
    }
  }

  return (
    <div className="settings-llm-provider">
      <div className={'settings-field' + (endpoints.length ? '' : ' is-wide')}>
        <span>服务商</span>
        <ProviderCombobox
          value={llm.provider}
          protocol={llm.protocol}
          providers={providers}
          onChange={onProviderChange}
        />
      </div>
      {endpoints.length > 0 && (
        <label className="settings-field">
          <span>{provider.id === 'mimo' ? '计费方式与区域' : '服务区域'}</span>
          <select value={address} onChange={event => changeUrl(event.target.value)}>
            {!endpoints.some(item => item.url === address) &&
              <option value={address}>{address ? '当前地址' : '默认线路（沿用原配置）'}</option>}
            {endpoints.map(item => <option key={item.url} value={item.url}>{item.label}</option>)}
          </select>
        </label>
      )}

      {needsUrl ? (
        <label className="settings-field is-wide">
          <span>API 地址</span>
          <input type="url" autoComplete="off" spellCheck={false} value={llm.base_url || ''}
            onChange={event => changeUrl(event.target.value)}
            placeholder={llm.protocol === 'anthropic' ? 'https://api.example.com' : 'https://api.example.com/v1'} />
        </label>
      ) : address || sites.length ? (
        <div className="settings-endpoint">
          <span>{address || '沿用原配置的默认线路'}</span>
          {unknownSite && <span className="settings-site-warning">
            {endpoints.length ? '该地址不在预设中，请核对并重新选择站点。' : '该地址与官方预设不同，请核对后再拉取。'}
          </span>}
          {(!address || unknownSite) && !endpoints.length && (
            <button type="button" onClick={() => changeUrl(sites[0])}>使用官方地址</button>
          )}
        </div>
      ) : null}
      {fixAnthropic && <div className="settings-endpoint">
        <span className="settings-site-warning">Anthropic 兼容接口会自动添加 /v1/messages，建议移除地址中的重复路径。</span>
        <button type="button" onClick={() => changeUrl(address.replace(/\/v1(?:\/messages|\/models)?\/?$/, ''))}>修正地址</button>
      </div>}

      {credentials.map(field => {
        const key = field.id === 'api_key'
        return <div key={field.id} className={'settings-field' + (credentials.length === 1 ? ' is-wide' : '')}>
          <label htmlFor={fieldId + field.id}>{key ? '生文 API Key' : field.label || field.id}
            {field.required === false && '（可选）'}
          </label>
          <input
            id={fieldId + field.id}
            key={selected}
            type={key || field.secret ? 'password' : 'text'}
            autoComplete={key || field.secret ? 'new-password' : 'off'}
            placeholder={key ? '输入服务商提供的 API Key' : ''}
            value={(key ? llm.api_key : llm.provider_options?.[field.id]) || ''}
            onChange={event => changeCredential(field.id, event.target.value)}
          />
        </div>
      })}

      <div className="settings-field is-wide">
        <span>模型</span>
        <div className="settings-model-row">
          <ModelCombobox
            key={selected}
            ref={picker}
            value={llm.model || ''}
            models={models}
            editable={custom}
            protocol={llm.protocol}
            onChange={model => onChange({ ...llm, model })}
          />
          {provider.supports_live_models && (
            <button type="button" className="button button-secondary model-fetch" onClick={pull}
              disabled={loading || missingKey || Boolean(needsSite)} aria-label="拉取模型"
              title={needsSite ? '请先确定 API 地址' : missingKey ? '请先输入 API Key' : '获取当前账号的模型列表'}>
              {loading ? <LoaderCircle className="spin" size={15} aria-hidden="true" /> : <RefreshCw size={15} aria-hidden="true" />}
              {loading ? '拉取中…' : '拉取模型'}
            </button>
          )}
        </div>
        {provider.config_status === 'advanced' && <small>此服务商需要额外的运行环境配置。</small>}
        {needsSite && !unknownSite && !needsUrl && provider.supports_live_models &&
          <small>拉取前请选择服务地址，切换地址后需重新输入 Key。</small>}
        {syncState.message && (
          <small className={'settings-sync-status is-' + syncState.status} role={syncState.status === 'error' ? 'alert' : 'status'}>
            {syncState.message}
          </small>
        )}
      </div>
    </div>
  )
}
