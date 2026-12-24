export const AGNES_PRESET = {
  api_url: 'https://apihub.agnes-ai.com/v1/images/generations',
  model: 'agnes-image-2.1-flash',
}

// Old servers have no catalogue. Keep their single endpoint editable.
export const FALLBACK_IMAGE_PROVIDERS = [
  { id: 'agnes', name: 'Agnes', ...AGNES_PRESET, sizes: ['auto', '1024x1024', '1024x576', '576x1024'] },
  { id: 'custom', name: '自定义 OpenAI 兼容接口', api_url: '', model: '' },
]

export function normalizeImageConfig(source = {}) {
  const legacyAgnes = !source.api_url || source.api_url === AGNES_PRESET.api_url
  const connections = Array.isArray(source.connections) && source.connections.length
    ? source.connections
    : [{
        id: 'legacy',
        name: source.name || (legacyAgnes ? 'Agnes' : '自定义生图'),
        provider: source.provider || (legacyAgnes ? 'agnes' : 'custom'),
        model: source.model || (legacyAgnes ? AGNES_PRESET.model : ''),
        size: source.size || 'auto',
        api_url: source.api_url || AGNES_PRESET.api_url,
        api_key: source.api_key || '',
        has_api_key: Boolean(source.has_api_key),
      }]
  const current = connections.find(entry => entry.id === source.default_connection_id) || connections[0]
  return { ...current, default_connection_id: current.id, connections }
}

// Secrets should never be returned by the API. Also hide older server responses.
export function imageFormFromResponse(source) {
  const image = normalizeImageConfig(source)
  return normalizeImageConfig({
    default_connection_id: image.default_connection_id,
    connections: image.connections.map(entry => ({
      ...entry,
      has_api_key: Boolean(entry.has_api_key || entry.api_key),
      api_key: '',
      clear_api_key: false,
    })),
  })
}

export function imageSettingsPayload({ default_connection_id, connections }) {
  return {
    default_connection_id,
    connections: connections.map(({ id, name, provider, api_url, model, size, api_key, clear_api_key }) => ({
      id, provider, name: name.trim(), model: model.trim(), api_url: api_url.trim(), size,
      ...(clear_api_key ? { clear_api_key: true } : api_key?.trim() ? { api_key: api_key.trim() } : {}),
    })),
  }
}

export function changedImageEndpoint(entry, original) {
  return Boolean(original?.has_api_key && (
    entry.provider !== original.provider || entry.api_url.trim() !== original.api_url.trim()
  ))
}

export function imageKeyReady(entry, original) {
  return !entry.clear_api_key && Boolean(
    entry.api_key?.trim() || (entry.has_api_key && !changedImageEndpoint(entry, original))
  )
}

export function validateImageAddress(value) {
  const address = value.trim()
  if (address.includes('{WorkspaceId}')) return '请把地址中的 {WorkspaceId} 替换为百炼工作空间 ID'
  if (!URL.canParse(address)) return '请输入完整的生图 API 地址'
  const url = new URL(address)
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || /[?#]/.test(address)) {
    return '请使用不含账号、密码、查询参数或片段的 HTTP 或 HTTPS 地址'
  }
  return ''
}

export function validateImageConfig(image, savedImage) {
  for (const entry of image.connections) {
    const error = message => ({ id: entry.id, message })
    if (!entry.name.trim()) return error('请输入连接名称')
    if (!entry.model.trim()) return error('请输入生图模型名称')
    const addressError = validateImageAddress(entry.api_url)
    if (addressError) return error(addressError)
    const original = savedImage?.connections.find(item => item.id === entry.id)
    if (changedImageEndpoint(entry, original) && !entry.clear_api_key && !entry.api_key?.trim()) {
      return error('服务商或地址已更改，请重新输入 API Key 或勾选清除原 Key')
    }
  }
  return null
}
