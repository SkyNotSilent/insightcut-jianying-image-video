import { MemoryRouter } from 'react-router'
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'
import { SettingsPage } from './SettingsPage'
import { fetchImageModels, getConfig, trialImageConnection, updateConfig } from '../api/task'

vi.mock('../api/task', () => ({
  fetchImageModels: vi.fn(),
  getConfig: vi.fn(),
  getLlmProviders: async () => ({ providers: [] }),
  getLlmProviderModels: async () => ({ models: [] }),
  getVoiceClones: async () => [],
  getVoices: async () => [{ provider: 'doubao', id: 'xiaoming', name: '小明' }],
  updateConfig: vi.fn(),
  trialImageConnection: vi.fn(),
}))

const providers = [
  { id: 'agnes', name: 'Agnes', api_url: 'https://apihub.agnes-ai.com/v1/images/generations', model: 'agnes-image-2.1-flash' },
  { id: 'openai', name: 'OpenAI Images', api_url: 'https://api.openai.com/v1/images/generations', model: 'gpt-image-1' },
  { id: 'qwen', name: '百炼 Qwen-Image', api_url: 'https://{WorkspaceId}.example.com/v1/images/generations', model: 'qwen-image-2.1-pro' },
  { id: 'seedream', name: '豆包 Seedream', api_url: 'https://ark.example.com/api/v3/images/generations', model: 'doubao-seedream' },
  { id: 'gemini', name: 'Google Gemini', api_url: 'https://example.com/v1beta/models/{model}:generateContent', model: 'gemini-image', sizes: ['auto', '9:16'] },
  { id: 'custom', name: '自定义', api_url: '', model: '' },
]
const agnes = {
  id: 'personal', name: '个人', provider: 'agnes', size: 'auto', model: providers[0].model,
  api_url: providers[0].api_url, has_api_key: true, api_key: '',
}
const initial = {
  revision: 'v1', image_providers: providers,
  image: { default_connection_id: agnes.id, connections: [agnes] },
}

async function openSettings(config = initial) {
  getConfig.mockResolvedValue(config)
  updateConfig.mockImplementation(async payload => ({
    ...config,
    revision: 'v2',
    image: {
      ...payload.image,
      connections: payload.image.connections.map(entry => ({
        ...entry, api_key: '', has_api_key: !entry.clear_api_key && Boolean(entry.api_key || entry.id === agnes.id),
      })),
    },
  }))
  const user = userEvent.setup()
  render(<MemoryRouter><SettingsPage /></MemoryRouter>)
  const form = within(await screen.findByRole('group', { name: '生图连接' }))
  return { user, form }
}

function change(element, value) {
  fireEvent.change(element, { target: { value } })
}

describe('生图连接设置', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('requires consent for a paid trial, then previews a blob for the current saved revision only', async () => {
    const create = vi.fn(() => 'blob:trial')
    const revoke = vi.fn()
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = create
      static revokeObjectURL = revoke
    })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    const blob = new Blob(['test-image'], { type: 'image/png' })
    trialImageConnection.mockResolvedValue(blob)
    const { form, user } = await openSettings()
    const trial = form.getByRole('button', { name: '试生成一张' })
    expect(trialImageConnection).not.toHaveBeenCalled()
    await user.click(trial)
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('可能产生费用'))
    expect(trialImageConnection).not.toHaveBeenCalled()
    change(form.getByLabelText('模型名称'), 'my-image-model')
    expect(trial).toBeDisabled()
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    await user.click(trial)
    expect(trialImageConnection).toHaveBeenCalledExactlyOnceWith('personal', 'v2')
    expect(create).toHaveBeenCalledWith(blob)
    expect(await form.findByRole('img', { name: /个人.*试生成/ })).toHaveAttribute('src', 'blob:trial')
    await user.click(form.getByRole('button', { name: '新增连接' }))
    expect(form.queryByRole('img')).not.toBeInTheDocument()
    expect(form.getByRole('button', { name: '试生成一张' })).toBeDisabled()
    expect(revoke).toHaveBeenCalledWith('blob:trial')
  })

  it('loads an old single endpoint and supports a new connection without changing the project default', async () => {
    const { form, user } = await openSettings({
      revision: 'v1',
      image: { api_url: agnes.api_url, model: agnes.model, size: '1024x1024', has_api_key: true },
    })
    expect(form.getByLabelText('生图服务商')).toHaveValue('agnes')
    expect(form.getByLabelText('图片尺寸')).toHaveValue('1024x1024')
    expect(form.getByLabelText('生图 API Key')).toHaveValue('')
    expect(updateConfig).not.toHaveBeenCalled()
    await user.click(form.getByRole('button', { name: '新增连接' }))
    change(form.getByLabelText('生图服务商'), 'custom')
    change(form.getByLabelText('API 地址'), 'https://example.com/v1')
    change(form.getByLabelText('模型名称'), 'custom-name')
    change(form.getByLabelText('生图 API Key'), 'only-new')
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    const { image } = updateConfig.mock.calls[0][0]
    expect(image.default_connection_id).toBe('legacy')
    expect(image.connections[0]).toMatchObject({ id: 'legacy', size: '1024x1024' })
    expect(image.connections[0].api_key).toBeFalsy()
    expect(image.connections[1]).toMatchObject({
      provider: 'custom', api_url: 'https://example.com/v1', model: 'custom-name', api_key: 'only-new',
    })
  })

  it('uses the server presets and saves only images without discarding other unsaved fields or reusing entered keys', async () => {
    const { form, user } = await openSettings()
    const concurrency = screen.getByRole('spinbutton', { name: /提示词并发/ })
    change(concurrency, '6')
    await user.click(form.getByRole('button', { name: '新增连接' }))
    for (const provider of providers.slice(1, 5)) {
      change(form.getByLabelText('生图服务商'), provider.id)
      expect(form.getByLabelText('API 地址')).toHaveValue(provider.api_url)
      expect(form.getByLabelText('模型名称')).toHaveValue(provider.model)
    }
    change(form.getByLabelText('图片尺寸'), '9:16')
    change(form.getByLabelText('连接名称'), '团队')
    change(form.getByLabelText('生图 API Key'), 'team-key')
    await user.click(form.getByRole('button', { name: '设为新项目默认' }))
    await user.click(form.getByRole('button', { name: /编辑.*个人/ }))
    expect(form.getByLabelText('生图 API Key')).toHaveValue('')
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    const payload = updateConfig.mock.calls[0][0]
    expect(Object.keys(payload).sort()).toEqual(['image', 'revision'])
    expect(payload.revision).toBe('v1')
    const [personal, team] = payload.image.connections
    expect(personal.api_key).toBeFalsy()
    expect(team).toMatchObject({ provider: 'gemini', size: '9:16', api_key: 'team-key', name: '团队' })
    expect(team.id).toMatch(/^[a-z0-9-]{36}$/)
    expect(payload.image.default_connection_id).toBe(team.id)
    expect(concurrency).toHaveValue(6)
    await user.click(form.getByRole('button', { name: /编辑.*团队/ }))
    expect(form.getByLabelText('生图 API Key')).toHaveValue('')
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    expect(updateConfig.mock.calls[1][0].revision).toBe('v2')
    expect(JSON.stringify(updateConfig.mock.calls[1][0])).not.toContain('team-key')
  })

  it('requires a new key or explicit removal when an endpoint changes, and rejects a workspace placeholder', async () => {
    const { form, user } = await openSettings()
    change(form.getByLabelText('生图 API Key'), 'draft-at-old-endpoint')
    change(form.getByLabelText('生图服务商'), 'qwen')
    expect(form.getByLabelText('生图 API Key')).toHaveValue('')
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    expect(form.getByRole('alert')).toHaveTextContent('工作空间')
    change(form.getByLabelText('API 地址'), 'https://new.example.com/v1')
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    expect(form.getByRole('alert')).toHaveTextContent('重新输入')
    expect(updateConfig).not.toHaveBeenCalled()
    await user.click(form.getByLabelText('保存时清除原 Key'))
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    const payload = updateConfig.mock.calls[0][0]
    expect(payload.image.connections[0]).toMatchObject({ id: agnes.id, clear_api_key: true })
    expect(JSON.stringify(payload)).not.toContain('draft-at-old-endpoint')
  })

  it('blocks credentials in the URL and preserves an unsaved connection when the server revision changes', async () => {
    const { form, user } = await openSettings()
    const save = form.getByRole('button', { name: '保存生图配置' })
    change(form.getByLabelText('API 地址'), 'https://example.com/v1?key=unsafe')
    await user.click(save)
    expect(form.getByRole('alert')).toHaveTextContent('查询参数')
    expect(updateConfig).not.toHaveBeenCalled()
    change(form.getByLabelText('API 地址'), 'https://example.com/v1')
    change(form.getByLabelText('生图 API Key'), 'my-new-draft')
    updateConfig.mockRejectedValueOnce({ response: { status: 409 } })
    await user.click(save)
    expect(form.getByRole('alert')).toHaveTextContent('配置已被修改')
    expect(form.getByLabelText('生图 API Key')).toHaveValue('my-new-draft')
    expect(form.getByRole('button', { name: '试生成一张' })).toBeDisabled()
    expect(form.queryByText('my-new-draft')).not.toBeInTheDocument()
  })

  it('supports separate keys for the same provider and requires confirmation before removing a connection', async () => {
    const { form, user } = await openSettings()
    expect(form.getByRole('button', { name: '删除连接' })).toBeDisabled()
    change(form.getByLabelText('生图 API Key'), 'personal-key')
    await user.click(form.getByRole('button', { name: '新增连接' }))
    change(form.getByLabelText('生图 API Key'), 'second-key')
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    const entries = updateConfig.mock.calls[0][0].image.connections
    expect(entries.map(item => item.api_key)).toEqual(['personal-key', 'second-key'])
    expect(entries.map(item => item.provider)).toEqual(['agnes', 'agnes'])
    await user.click(form.getByRole('button', { name: '删除连接' }))
    await user.click(screen.getByRole('button', { name: '取消' }))
    expect(form.getAllByRole('button', { name: /编辑.*连接/ })).toHaveLength(2)
    await user.click(form.getByRole('button', { name: '删除连接' }))
    await user.click(screen.getByRole('button', { name: '确认删除' }))
    expect(form.getByLabelText('连接名称')).toHaveValue('个人')
    expect(form.getByRole('button', { name: '删除连接' })).toBeDisabled()
    expect(updateConfig).toHaveBeenCalledTimes(1)
  })

  it('preserves stored credentials in global saves and never sends the preset catalogue', async () => {
    const { user } = await openSettings({
      ...initial,
      llm: { provider: 'custom', api_key: 'llm', base_url: 'https://llm.example.com', model: 'chat' },
      tts: { enabled_providers: ['doubao'], api_url: 'https://tts.example.com', appid: 'id', token: 'token' },
    })
    await user.click(screen.getByRole('button', { name: '保存配置' }))
    await waitFor(() => expect(updateConfig).toHaveBeenCalledTimes(1))
    const payload = updateConfig.mock.calls[0][0]
    expect(payload.image_providers).toBeUndefined()
    expect(payload.image.connections[0].api_key).toBeFalsy()
    expect(payload.image.connections[0].has_api_key).toBeUndefined()
    expect(payload.image.api_key).toBeUndefined()
  })
})

describe('生图模型目录', () => {
  const result = {
    models: [{ id: 'vendor/image-v2', label: 'Image V2' }],
    unverified_models: [{ id: 'private-deployment', label: 'Private Deployment' }],
    truncated: true,
  }

  it('pulls from an unsaved channel before a model is entered and lets the user choose', async () => {
    fetchImageModels.mockResolvedValueOnce(result)
    const { form, user } = await openSettings()
    await user.click(form.getByRole('button', { name: '新增连接' }))
    change(form.getByLabelText('生图服务商'), 'custom')
    const pull = form.getByRole('button', { name: '拉取模型' })
    expect(pull).toBeDisabled()
    change(form.getByLabelText('API 地址'), 'https://gateway.test/v1')
    change(form.getByLabelText('生图 API Key'), 'draft-test')
    await user.click(pull)
    expect(fetchImageModels.mock.calls[0][0]).toEqual({
      connection_id: expect.any(String), provider: 'custom',
      api_url: 'https://gateway.test/v1', api_key: 'draft-test', revision: 'v1',
    })
    const picker = form.getByRole('combobox', { name: '模型名称' })
    expect(picker).toHaveValue('')
    expect(form.getByText(/部分/)).toBeVisible()
    expect(form.getByRole('group', { name: /未标注/ })).toHaveTextContent('Private Deployment')
    await user.click(form.getByRole('option', { name: /Image V2/ }))
    expect(picker).toHaveValue('vendor/image-v2')
    expect(updateConfig).not.toHaveBeenCalled()
    expect(trialImageConnection).not.toHaveBeenCalled()
    await user.click(form.getByRole('button', { name: '保存生图配置' }))
    expect(updateConfig.mock.calls[0][0].image.connections[1].model).toBe('vendor/image-v2')
  })

  it('references saved keys by revision and drops requests when the key or address changes', async () => {
    let finish
    fetchImageModels.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const { form, user } = await openSettings()
    const pull = form.getByRole('button', { name: '拉取模型' })
    await user.click(pull)
    const [payload, signal] = fetchImageModels.mock.calls[0]
    expect(payload).toEqual({
      connection_id: agnes.id, revision: 'v1', provider: 'agnes', api_url: agnes.api_url,
    })
    expect(pull).toBeDisabled()
    change(form.getByLabelText('生图 API Key'), 'other-account')
    expect(signal.aborted).toBe(true)
    finish(result)
    await user.click(form.getByLabelText('模型名称'))
    expect(form.queryByText('Image V2')).not.toBeInTheDocument()
    change(form.getByLabelText('API 地址'), 'https://another.test')
    expect(pull).toBeDisabled()
    change(form.getByLabelText('生图 API Key'), 'another-key')
    expect(pull).toBeEnabled()
    await user.click(form.getByLabelText('保存时清除原 Key'))
    expect(pull).toBeDisabled()
  })

  it('keeps the last choices and manual entry when a provider fails and never echoes upstream details', async () => {
    fetchImageModels.mockResolvedValueOnce(result)
      .mockRejectedValueOnce({ response: { status: 404, data: { detail: 'secret-data' } } })
    const { form, user } = await openSettings()
    const pull = form.getByRole('button', { name: '拉取模型' })
    await user.click(pull)
    await user.keyboard('{Escape}')
    await user.click(pull)
    expect(await form.findByRole('alert')).toHaveTextContent(/手动/)
    expect(form.queryByText(/secret-data/)).not.toBeInTheDocument()
    const picker = form.getByLabelText('模型名称')
    expect(picker).toHaveValue(agnes.model)
    await user.click(picker)
    expect(form.getByRole('option', { name: /Image V2/ })).toBeVisible()
    change(picker, 'manual-v3')
    await user.tab()
    expect(picker).toHaveValue('manual-v3')
  })
})

it('keeps an unlisted legacy image provider editable if its preset is unavailable', async () => {
  const { form } = await openSettings({
    ...initial, image: { ...initial.image, connections: [{ ...agnes, provider: 'old-channel' }] },
  })
  const model = form.getByLabelText('模型名称')
  change(model, 'handwritten')
  expect(model).toHaveValue('handwritten')
})
