import { providerDraftKey, providerMenuGroups } from '../lib/llmProviderCatalog'
import { CatalogPicker } from './CatalogPicker'

export function ProviderCombobox({ value, protocol, providers = [], onChange }) {
  const groups = providerMenuGroups(providers)
  const key = 'provider:' + providerDraftKey(value, protocol)
  const selected = groups.flatMap(group => group.items).find(item => item.optionKey === key)
  return <CatalogPicker
    provider
    label="生文服务商"
    placeholder="搜索服务商、别名或 ID"
    groups={groups}
    selectedKey={key}
    value={selected?.name || value || ''}
    onSelect={onChange}
  />
}
