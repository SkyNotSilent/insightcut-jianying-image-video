import { modelGroups } from '../lib/llmProviderCatalog'
import { CatalogPicker } from './CatalogPicker'

export function ModelCombobox({ ref, value, models = [], onChange, editable, protocol }) {
  const selected = models.find(model => model.id === value)
  // Custom gateways own the full model ID. Hide exactly one LiteLLM adapter prefix.
  const prefix = protocol + '/'
  const raw = id => id.startsWith(prefix) ? id.slice(prefix.length) : id
  const groups = modelGroups(models)
  if (editable) {
    for (const group of groups) {
      group.items = group.items.map(item => ({ ...item, id: raw(item.id), stored: item.id }))
    }
  }
  return <CatalogPicker
    ref={ref}
    label="生文模型"
    placeholder={editable ? '选择或输入模型 ID' : '搜索模型名称或 ID'}
    groups={groups}
    selectedKey={'model:' + value}
    value={editable ? raw(value) : selected?.label || value || ''}
    onSelect={item => onChange(item.stored || item.id)}
    onInput={editable ? id => onChange(id.includes('/') ? prefix + id : id) : undefined}
  />
}
