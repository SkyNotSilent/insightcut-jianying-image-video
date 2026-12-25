import { useId, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { Check, ChevronDown, Search } from 'lucide-react'
import { preventComboboxOptionBlur } from '../lib/comboboxInteractions'
import { ProviderIcon } from './ProviderIcon'

function matches(item, query) {
  return !query || [item.name, item.id, item.label, ...(item.aliases || [])]
    .some(term => term?.toLocaleLowerCase().includes(query))
}

export function CatalogPicker({
  ref, label, placeholder, groups, selectedKey, value, onSelect, onInput, provider = false,
}) {
  const id = useId()
  const input = useRef(null)
  const list = useRef(null)
  const previous = useRef(value)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(-1)
  const search = query.trim().toLocaleLowerCase()
  const filtered = open ? groups.map(group => ({
    ...group, items: group.items.filter(item => matches(item, search)),
  })).filter(group => group.items.length > 0) : []
  const options = filtered.flatMap(group => group.items)
  const optionId = item => id + '-' + item.optionKey

  const show = () => {
    if (open) return
    previous.current = value
    setActive(-1)
    setQuery('')
    setOpen(true)
  }

  useImperativeHandle(ref, () => ({
    show() {
      input.current.focus()
      show()
    },
  }))

  useLayoutEffect(() => {
    if (!open) return
    const position = () => {
      const { top, bottom } = input.current.getBoundingClientRect()
      const panel = input.current.closest('.settings-page')
      const footer = panel?.querySelector('.settings-actions')?.getBoundingClientRect()
      const below = (footer?.top || window.innerHeight) - bottom - 12
      const header = document.querySelector('.global-task-bar')?.getBoundingClientRect()
      const overlay = panel?.closest('.workspace-settings-overlay')?.getBoundingClientRect()
      const navigation = panel?.querySelector('.settings-section-nav')
      const navHeight = navigation && window.innerWidth <= 766 ? navigation.offsetHeight : 0
      const above = top - (overlay?.top || header?.bottom || 0) - navHeight - 12
      const up = below < 300 && above > below
      list.current.classList.toggle('opens-up', up)
      list.current.style.setProperty('--menu-space', Math.max(140, up ? above : below) + 'px')
    }
    position()
    window.addEventListener('resize', position)
    return () => window.removeEventListener('resize', position)
  }, [open])

  const select = item => {
    setOpen(false)
    onSelect(item)
  }
  const handleKey = event => {
    if (event.nativeEvent.isComposing) return
    if (open && event.key === 'Escape') {
      event.preventDefault()
      if (onInput && value !== previous.current) onInput(previous.current)
      setOpen(false)
    } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault()
      if (!open) {
        show()
        return
      }
      if (!options.length) return
      const down = event.key === 'ArrowDown'
      const next = active < 0 ? (down ? 0 : options.length - 1)
        : (active + (down ? 1 : -1) + options.length) % options.length
      setActive(next)
      document.getElementById(optionId(options[next]))?.scrollIntoView?.({ block: 'nearest' })
    } else if (open && event.key === 'Enter') {
      event.preventDefault()
      const target = options[active] || (!onInput && search && options[0])
      if (target) select(target)
      else setOpen(false)
    }
  }
  const selected = provider && groups.flatMap(group => group.items).find(item => item.optionKey === selectedKey)
  return (
    <div className={'provider-combobox' + (provider ? ' provider-picker' : '')}>
      {provider && <span className="provider-picker-icon">
        {open ? <Search size={17} aria-hidden="true" /> : <ProviderIcon id={selected?.id} />}
      </span>}
      <input
        ref={input}
        role="combobox"
        aria-label={label}
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-activedescendant={open && options[active] ? optionId(options[active]) : undefined}
        autoComplete="off"
        spellCheck={false}
        value={open && !onInput ? query : value}
        placeholder={placeholder}
        onFocus={() => {
          show()
          if (onInput) input.current.select()
        }}
        onClick={show}
        onChange={event => {
          if (!open) show()
          setQuery(event.target.value)
          setActive(-1)
          if (list.current) list.current.scrollTop = 0
          onInput?.(event.target.value)
        }}
        onKeyDown={handleKey}
        onBlur={() => setOpen(false)}
      />
      <ChevronDown className="provider-combobox-chevron" size={17} aria-hidden="true" />
      {open && (
        <div ref={list} id={id} role="listbox" aria-label={label + '列表'} className="provider-combobox-list"
          onMouseDown={preventComboboxOptionBlur}>
          {filtered.map(group => (
            <div key={group.key} className={'provider-option-group is-' + group.key} role="group" aria-label={group.label}>
              <strong>{group.label}</strong>
              {group.items.map(item => {
                const chosen = selectedKey === item.optionKey
                const title = provider ? item.name : item.label
                return (
                  <div
                    id={optionId(item)}
                    key={item.optionKey}
                    role="option"
                    aria-selected={chosen}
                    className={'provider-option' + (options[active] === item ? ' is-active' : '')}
                    onClick={() => select(item)}
                    title={provider ? item.name : item.id}
                  >
                    {provider && <ProviderIcon id={item.id} />}
                    <span>{title}{!provider && item.id !== title && <small>{item.id}</small>}</span>
                    {chosen && <Check size={15} aria-hidden="true" />}
                  </div>
                )
              })}
            </div>
          ))}
          {!options.length && <p className="provider-combobox-empty">
            {provider ? '未找到服务商，试试品牌名或简称' : onInput ? '可直接使用输入的模型 ID' : '未找到匹配的模型'}
          </p>}
        </div>
      )}
    </div>
  )
}
