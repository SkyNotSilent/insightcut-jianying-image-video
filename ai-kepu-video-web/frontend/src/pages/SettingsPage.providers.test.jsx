import { MemoryRouter } from 'react-router'
import { render, screen, within, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'
import { SettingsPage } from './SettingsPage'
import { getConfig, getLlmProviders, refreshLlmProviderModels, updateConfig } from '../api/task'

vi.mock('../api/task', () => ({
  updateConfig: vi.fn(),
  getConfig: vi.fn(),
  getLlmProviders: vi.fn(),
  getLlmProviderModels: async () => ({ models: [] }),
  refreshLlmProviderModels: vi.fn(),
  getVoiceClones: async () => [],
  getVoices: async () => [],
}))

const official = {
  zai: '智谱 GLM', openai: 'OpenAI', anthropic: 'Anthropic', moonshot: 'Kimi',
  mimo: '小米 MiMo', minimax: 'MiniMax', deepseek: 'DeepSeek',
}
const endpoints = [
  { label: '中国大陆', url: 'https://cn.example.com/v1' },
  { label: '国际', url: 'https://intl.example.com/v1' },
]

async function openSettings() {
  getConfig.mockResolvedValue({
    revision: 'revision-1',
    llm: { provider: 'openai', api_key: 'existing-account', model: 'openai/legacy' },
  })
  getLlmProviders.mockResolvedValue({
    providers: [
      { id: 'aws', name: 'Amazon', group: 'all' },
      { id: 'custom', name: '自定义兼容接口' },
      ...Object.entries(official).reverse().map(([id, name]) => ({
        id, name, ...(id === 'openai' ? { preset_base_url: 'https://api.openai.com/v1' } : {}),
        aliases: id === 'moonshot' ? ['月之暗面'] : [],
        ...(id === 'moonshot' ? {
          endpoint_options: endpoints,
          preset_base_url: endpoints[0].url, default_base_url: endpoints[1].url,
        } : {}),
      })),
    ].map(provider => ({
      ...provider, supports_live_models: true,
      credential_fields: [{ id: 'api_key', secret: true, label: 'API Key' }],
    })),
  })
  const user = userEvent.setup()
  render(<MemoryRouter><SettingsPage /></MemoryRouter>)
  const picker = await screen.findByRole('combobox', { name: '生文服务商' })
  const form = within(picker.closest('section'))
  const select = async name => {
    await user.click(picker)
    await user.click(form.getByRole('option', { name }))
  }
  return { user, picker, form, select }
}

it('puts common providers and both compatible protocols first and searches the full catalogue', async () => {
  const { user, picker, form } = await openSettings()
  await user.click(picker)
  const menu = within(form.getByRole('listbox'))
  const labels = menu.getAllByRole('option').map(option => option.textContent)
  expect(labels.slice(0, 9)).toEqual([...Object.values(official), 'OpenAI 兼容', 'Anthropic 兼容'])
  await user.type(picker, 'Amazon')
  expect(menu.getByRole('option', { name: 'Amazon' })).toBeVisible()
  await user.keyboard('{Escape}')
  expect(picker).toHaveValue('OpenAI')
  await user.click(picker)
  fireEvent.change(picker, { target: { value: '月之暗面' } })
  await user.keyboard('{ArrowDown}{Enter}')
  expect(picker).toHaveValue('Kimi')
  const region = form.getByLabelText('服务区域')
  expect(region).toHaveValue(endpoints[0].url)
  const key = form.getByLabelText('生文 API Key')
  expect(key).toHaveValue('')
  await user.type(key, 'china-only')
  await user.selectOptions(region, endpoints[1].url)
  expect(key).toHaveValue('')
})

it('keeps independent custom protocol drafts and invalidates account choices on address changes', async () => {
  const { form, user, select } = await openSettings()
  await select('OpenAI 兼容')
  const address = () => form.getByLabelText('API 地址')
  const key = () => form.getByLabelText('生文 API Key')
  const model = () => form.getByRole('combobox', { name: '生文模型' })
  fireEvent.change(address(), { target: { value: 'https://gateway.test/v1' } })
  fireEvent.change(key(), { target: { value: 'first-draft' } })
  fireEvent.change(model(), { target: { value: 'manual-model' } })
  await select('Anthropic 兼容')
  expect(key()).toHaveValue('')
  expect(address()).toHaveValue('')
  expect(model()).toHaveValue('')
  fireEvent.change(address(), { target: { value: 'https://other.test' } })
  fireEvent.change(key(), { target: { value: 'second-draft' } })
  refreshLlmProviderModels.mockResolvedValueOnce({ models: [{ id: 'account-model', sources: ['account'] }] })
  await user.click(form.getByRole('button', { name: '拉取模型' }))
  expect(refreshLlmProviderModels).toHaveBeenCalledWith('custom', expect.objectContaining({
    protocol: 'anthropic', base_url: 'https://other.test', api_key: 'second-draft',
  }))
  await user.click(model())
  expect(form.getByRole('option', { name: /account-model/ })).toBeVisible()
  await user.type(address(), '/new')
  expect(key()).toHaveValue('')
  await user.click(model())
  expect(form.queryByRole('option', { name: /account-model/ })).not.toBeInTheDocument()
  await select('OpenAI 兼容')
  expect(address()).toHaveValue('https://gateway.test/v1')
  expect(key()).toHaveValue('first-draft')
  expect(model()).toHaveValue('manual-model')
})

it('saves only text with unrelated drafts incomplete and keeps the latest revision', async () => {
  updateConfig.mockImplementation(async data => ({ ...data, revision: 'revision-2' }))
  const { form, user } = await openSettings()
  const images = within(screen.getByRole('group', { name: '生图连接' }))
  fireEvent.change(images.getByLabelText('生图 API Key'), { target: { value: 'image-draft' } })
  fireEvent.change(images.getByLabelText('模型名称'), { target: { value: '' } })
  const save = form.getByRole('button', { name: '保存生文配置' })
  await user.click(save)
  expect(updateConfig).toHaveBeenCalledWith({
    llm: expect.objectContaining({ model: 'openai/legacy', api_key: 'existing-account' }),
    revision: 'revision-1',
  })
  expect(images.getByLabelText('生图 API Key')).toHaveValue('image-draft')
  expect(images.getByLabelText('模型名称')).toHaveValue('')
  await user.click(save)
  expect(updateConfig.mock.calls[1][0].revision).toBe('revision-2')
})

it('never reuses the old custom address during a registry outage', async () => {
  getConfig.mockResolvedValueOnce({
    llm: { provider: 'custom', model: 'old-model', protocol: 'openai', base_url: 'https://old.test/v1', api_key: 'old-key' },
  })
  getLlmProviders.mockResolvedValueOnce({ providers: [] })
  const { form, user, select } = await openSettings()
  await select('Anthropic 兼容')
  await user.type(form.getByLabelText('生文 API Key'), 'different-key')
  expect(form.getByLabelText('API 地址')).toHaveValue('')
  expect(form.getByRole('button', { name: '拉取模型' })).toBeDisabled()
  expect(refreshLlmProviderModels).not.toHaveBeenCalled()
})

it('offers to fix an Anthropic URL and keeps a manually entered deployment on the selected protocol', async () => {
  updateConfig.mockImplementation(async data => ({ ...data, revision: 'revision-2' }))
  const { form, user, select } = await openSettings()
  await select('Anthropic 兼容')
  const address = form.getByLabelText('API 地址')
  fireEvent.change(address, { target: { value: 'https://provider.test/team/v1' } })
  expect(address).toHaveValue('https://provider.test/team/v1')
  await user.click(form.getByRole('button', { name: '修正地址' }))
  expect(address).toHaveValue('https://provider.test/team')
  fireEvent.change(form.getByLabelText('生文 API Key'), { target: { value: 'current' } })
  fireEvent.change(form.getByLabelText('生文模型'), { target: { value: 'vendor/sonnet' } })
  await user.click(form.getByRole('button', { name: '保存生文配置' }))
  expect(updateConfig).toHaveBeenCalledWith({
    llm: expect.objectContaining({ model: 'anthropic/vendor/sonnet', protocol: 'anthropic' }),
    revision: 'revision-1',
  })
})

it('warns about old non-standard sites until an explicit switch to the official host', async () => {
  getConfig.mockResolvedValueOnce({
    llm: { provider: 'openai', base_url: 'https://old.test', model: 'openai/legacy', api_key: 'legacy-only' },
  })
  const { form, user } = await openSettings()
  expect(form.getByText('https://old.test')).toBeVisible()
  expect(form.getByRole('button', { name: '拉取模型' })).toBeDisabled()
  await user.click(form.getByRole('button', { name: '使用官方地址' }))
  expect(form.getByText('https://api.openai.com/v1')).toBeVisible()
  expect(form.getByLabelText('生文 API Key')).toHaveValue('')
  expect(form.getByLabelText('生文模型')).toHaveValue('openai/legacy')
})
