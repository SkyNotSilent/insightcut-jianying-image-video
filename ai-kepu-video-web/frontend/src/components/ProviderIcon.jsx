import { Blocks, Cable } from 'lucide-react'

const logos = {
  zai: 'zhipu-color', openai: 'openai', anthropic: 'claude-color', moonshot: 'kimi-color',
  mimo: 'xiaomimimo', minimax: 'minimax-color', deepseek: 'deepseek-color',
  agnes: 'agnesai', gemini: 'gemini-color', qwen: 'qwen-color', dashscope: 'qwen-color',
  seedream: 'doubao-color', volcengine: 'volcengine-color', ollama: 'ollama', openrouter: 'openrouter',
}

export function ProviderIcon({ id }) {
  const logo = logos[id]
  if (logo) {
    return <img className="provider-icon" src={'/providers/' + logo + '.svg'} width="20" height="20" alt="" />
  }
  const Icon = id === 'custom' ? Cable : Blocks
  return <Icon className="provider-icon" size={18} aria-hidden="true" />
}
