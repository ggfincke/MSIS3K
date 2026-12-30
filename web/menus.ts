// web/menus.ts
// draw the hfr player's title, act, character, loading, pause & confirm menus from the state the parent passes in

import type {Flow, Page} from './flow.ts'
import {stages} from './maps.ts'
import {zones} from './settings.ts'

export interface MenuView {
  page: Page
  // the highlighted item on this page
  index: number
  // one-based display stage in campaign order
  act: number
  fromCode: boolean
  // 0..3 in the engine's character mode order
  character: number
  confirm: 'restart' | 'quit'
  pad: boolean
  lives: number
  // what the loading page waits for. a start under way has no way back
  pick: Flow['pick']
  starting: boolean
  percent: number
  // why the load stopped, or nothing
  fault: string
}

type Select = (index: number) => void

// one root's live screen & the callback its clicks reach
interface Mounted {
  key: string
  select: Select
  screen: HTMLElement
}

const BACK = -1
const TITLE_ITEMS = ['Start', 'Act Select', 'Enter Code', 'Options', 'Controls', 'Credits']
const CHARACTERS = ['Sonic & Tails', 'Sonic', 'Tails', 'Knuckles']
const PAUSE_ITEMS = ['Resume', 'Restart', 'Options', 'Quit']
const mounts = new WeakMap<HTMLElement, Mounted>()

const choices = stages.filter(stage => stage.selectable)

function el(tag: string, className: string, ...children: (Node | string)[]): HTMLElement {
  const node = document.createElement(tag)
  node.className = className
  node.append(...children)
  return node
}

function art(className: string, name: string): HTMLImageElement {
  const image = document.createElement('img')
  image.className = className
  image.src = './art/'+name+'.png'
  image.alt = ''
  image.draggable = false
  return image
}

// a clickable item; the parent owns the keyboard, so it stays out of the tab order
function button(className: string, index: number, ...children: (Node | string)[]): HTMLElement {
  const node = el('button', className, ...children)
  node.setAttribute('type', 'button')
  node.tabIndex = -1
  node.dataset.index = String(index)
  return node
}

function choice(label: string, index: number, note = ''): HTMLElement {
  const node = button('mm-choice mm-item', index, el('span', 'mm-choice-label', label))
  if (note) node.append(el('span', 'mm-choice-note', note))
  return node
}

function heading(label: string, id = ''): HTMLElement {
  const title = el('h1', 'mm-heading-text', label)
  if (id) title.id = id
  return el('header', 'mm-heading', title, el('p', 'mm-heading-side'))
}

function titlePage(): HTMLElement[] {
  const logo = el('h1', 'mm-logo', el('span', 'mm-logo-modern', 'Modern'), el('span', 'mm-logo-sonic', 'Sonic'),
    el('span', 'mm-logo-game', 'in Sonic 3 & Knuckles'))
  const list = el('nav', 'mm-list mm-title-list', ...TITLE_ITEMS.map((label, index) => choice(label, index)))
  list.setAttribute('aria-label', 'Main menu')
  return [el('div', 'mm-window', art('mm-landscape', 'loop')), logo, list]
}

function actsPage(): HTMLElement[] {
  const rows = zones.flatMap((zone, i) => {
    const entries = choices.filter(stage => stage.zone === i + 1)
    if (!entries.length) return []
    const label = el('span', 'mm-zone-label', zone)
    label.id = 'mm-zone-'+(i+1)
    const row = el('div', 'mm-zone', label)
    row.setAttribute('role', 'group')
    row.setAttribute('aria-labelledby', label.id)
    for (const {stage, shown, singleton} of entries) {
      const act = button('mm-act mm-item', stage-1, singleton ? 'Play' : String(shown))
      act.setAttribute('aria-label', singleton ? zone : zone+' Act '+shown)
      if (singleton) act.classList.add('mm-single')
      row.append(act)
    }
    return [row]
  })
  const preview = el('div', 'mm-preview', art('mm-scene', 'act-1'),
    el('p', 'mm-preview-zone'), el('p', 'mm-preview-act'))
  preview.setAttribute('aria-live', 'polite')
  preview.setAttribute('aria-atomic', 'true')
  const list = el('nav', 'mm-acts', ...rows)
  list.setAttribute('aria-label', 'Act Select')
  return [heading('Act Select'), list, preview]
}

function charactersPage(view: MenuView): HTMLElement[] {
  const allowed = stages[view.act-1]?.modes ?? []
  const cards = allowed.map(index => button('mm-character mm-item', index,
    el('span', 'mm-character-stage',
      ...(index === 0 ? [art('mm-partner', 'character-2')] : []),
      art('mm-character-art', 'character-'+index)),
    el('span', 'mm-character-name', CHARACTERS[index])))
  const nav = el('nav', 'mm-characters', ...cards)
  nav.setAttribute('aria-labelledby', 'mm-characters-title')
  return [heading('Character', 'mm-characters-title'), nav]
}

function loadingPage(view: MenuView): HTMLElement[] {
  const meter = document.createElement('progress')
  meter.className = 'mm-meter'
  meter.max = 100
  meter.setAttribute('aria-label', 'Load progress')
  const status = el('span', 'mm-strip-label')
  status.setAttribute('role', 'status')
  status.setAttribute('aria-live', 'polite')
  const percent = el('b', 'mm-percent')
  percent.setAttribute('aria-hidden', 'true')
  const strip = view.fault
    ? el('div', 'mm-strip', el('p', 'mm-fault', view.fault), choice('Retry', 0))
    : el('div', 'mm-strip', status, meter, percent)
  strip.tabIndex = -1
  if (view.fault) strip.setAttribute('role', 'alert')
  if (view.pick === 'code' || !stages[view.act-1]?.selectable) return [art('mm-backdrop', 'loop'), strip]
  return [art('mm-backdrop', 'act-'+view.act), art('mm-card', 'card-'+view.act), strip]
}

function pausePage(): HTMLElement[] {
  const items = PAUSE_ITEMS.map((label, index) => choice(label, index, label === 'Restart' ? '-1 life' : ''))
  const title = el('h1', 'mm-pause-title', 'Pause')
  title.id = 'mm-pause-title'
  const act = el('p', 'mm-pause-act')
  act.id = 'mm-pause-act'
  const list = el('nav', 'mm-list', ...items)
  list.setAttribute('aria-label', 'Pause menu')
  const dialog = el('section', 'mm-pause', title, act, list, el('p', 'mm-lives', 'Lives', el('b', 'mm-lives-count')))
  dialog.setAttribute('role', 'dialog')
  dialog.setAttribute('aria-modal', 'true')
  dialog.setAttribute('aria-labelledby', title.id)
  dialog.setAttribute('aria-describedby', act.id)
  return [dialog]
}

function confirmPage(action: MenuView['confirm']): HTMLElement[] {
  const restart = action === 'restart'
  const title = el('h1', 'mm-confirm-title', restart ? 'Restart act?' : 'Quit game?')
  title.id = 'mm-confirm-title'
  const text = el('p', 'mm-confirm-text')
  text.id = 'mm-confirm-text'
  const row = el('div', 'mm-confirm-row', choice('Cancel', 0), choice(restart ? 'Restart' : 'Quit', 1))
  row.setAttribute('role', 'group')
  row.setAttribute('aria-label', 'Confirmation actions')
  const dialog = el('section', 'mm-confirm', title, text, row)
  dialog.setAttribute('role', 'alertdialog')
  dialog.setAttribute('aria-modal', 'true')
  dialog.setAttribute('aria-labelledby', title.id)
  dialog.setAttribute('aria-describedby', text.id)
  return [dialog]
}

function footer(page: MenuView['page']): HTMLElement {
  const prompt = (action: string, label: string): HTMLElement => {
    const node = el('span', 'mm-prompt', el('kbd', 'mm-key mm-key-'+action), ' '+label)
    node.setAttribute('aria-hidden', 'true')
    return node
  }
  const bar = el('footer', 'mm-footer')
  if (page !== 'loading') bar.append(prompt('move', 'Move'), prompt('select', 'Select'))
  if (page !== 'title') {
    const label = page === 'pause' ? 'Resume' : page === 'confirm' ? 'Cancel' : 'Back'
    const keycap = el('kbd', 'mm-key mm-key-back')
    keycap.setAttribute('aria-hidden', 'true')
    const back = button('mm-back', BACK, keycap, label)
    back.tabIndex = 0
    back.setAttribute('aria-label', label)
    bar.append(back)
  }
  return bar
}

function build(view: MenuView): HTMLElement {
  const content = {
    title: titlePage, acts: actsPage, characters: () => charactersPage(view), loading: () => loadingPage(view),
    pause: pausePage, confirm: () => confirmPage(view.confirm),
  }[view.page]()
  return el('div', 'mm-screen mm-page-'+view.page, ...content, footer(view.page))
}

function setText(screen: HTMLElement, selector: string, text: string): void {
  const node = screen.querySelector(selector)
  if (node && node.textContent !== text) node.textContent = text
}

// the parts that change while a page stays up, including the single shared preview
function patch(root: HTMLElement, screen: HTMLElement, view: MenuView, rebuilt: boolean): void {
  const visible = !root.hidden
  const focused = typeof document !== 'undefined' ? document.activeElement : null
  const inside = Boolean(focused && screen.contains(focused))
  let activeItem: HTMLElement | null = null
  let newlySelected = false
  for (const item of screen.querySelectorAll<HTMLElement>('.mm-item')) {
    const active = Number(item.dataset.index) === view.index
    if (active) {
      newlySelected = !item.classList.contains('is-active')
      activeItem = item
    }
    item.classList.toggle('is-active', active)
    item.tabIndex = active ? 0 : -1
    if (active) item.setAttribute('aria-current', 'true')
    else item.removeAttribute('aria-current')
  }
  const act = view.page === 'acts' && view.index >= 0 ? view.index + 1 : view.act
  const stage = stages[act-1]
  const zone = stage ? zones[stage.zone-1] : ''
  const label = stage && !stage.singleton ? 'Act '+stage.shown : ''
  const place = label ? zone+' '+label : zone
  const scene = screen.querySelector('.mm-scene'), source = './art/act-'+act+'.png'
  if (scene && stage?.selectable && scene.getAttribute('src') !== source) scene.setAttribute('src', source)
  const side = view.page === 'characters' && view.fromCode ? 'Enter Code' : place
  setText(screen, '.mm-heading-side', view.page === 'acts' ? (stage ? 'Zone '+String(stage.zone).padStart(2,'0') : '') : side)
  setText(screen, '.mm-preview-zone', zone)
  setText(screen, '.mm-preview-act', label)
  setText(screen, '.mm-pause-act', place)
  setText(screen, '.mm-lives-count', '× '+view.lives)
  const cost = view.lives <= 1 ? 'This uses your last life and ends the game.' : 'This costs one life. You have '+view.lives+'.'
  setText(screen, '.mm-confirm-text', view.confirm === 'restart' ? cost : 'You will return to the title screen.')
  setText(screen, '.mm-strip-label', view.starting && view.percent === 100 ? 'Starting' : 'Loading')
  setText(screen, '.mm-percent', view.percent+'%')
  const meter = screen.querySelector('progress')
  if (meter) {
    meter.value = view.percent
    meter.setAttribute('aria-valuenow', String(view.percent))
    meter.setAttribute('aria-valuetext', view.percent+'%')
  }
  if (view.page === 'loading') screen.setAttribute('aria-busy', view.fault ? 'false' : 'true')
  const back = screen.querySelector<HTMLElement>('.mm-back')
  if (back) {
    back.toggleAttribute('hidden', view.starting)
    back.tabIndex = view.starting ? -1 : 0
  }
  const keys = view.pad ? {move: 'D-Pad', select: 'A', back: 'B'} : {move: 'Arrows', select: 'Enter', back: 'Esc'}
  for (const [action, key] of Object.entries(keys)) setText(screen, '.mm-key-'+action, key)

  if (visible && activeItem && (newlySelected || rebuilt || !inside || (back?.hidden && focused === back))) {
    activeItem.focus({preventScroll: true})
    const scrollTarget = view.page === 'acts' ? activeItem.parentElement : activeItem
    scrollTarget?.scrollIntoView({block: 'nearest', inline: 'nearest'})
  } else if (visible && !activeItem && (rebuilt || !inside || (back?.hidden && focused === back))) {
    screen.querySelector<HTMLElement>('.mm-strip')?.focus({preventScroll: true})
  }
}

// one listener pair per root for its whole life; clicks go to the latest render's select
function listen(root: HTMLElement): void {
  // a focused button would take the parent's next enter or space as a second click
  root.addEventListener('mousedown', event => {
    if (event.target instanceof Element && event.target.closest('button')) event.preventDefault()
  })
  root.addEventListener('click', event => {
    const item = (event.target as Element).closest<HTMLElement>('[data-index]')
    if (item) mounts.get(root)?.select(Number(item.dataset.index))
  })
}

// two views w/ the same key only differ in what patch updates
function keyOf(view: MenuView): string {
  if (view.page === 'characters') return 'characters-'+view.act
  if (view.page === 'confirm') return 'confirm-'+view.confirm
  if (view.page === 'loading') return ['loading', view.pick === 'code' ? 'code' : view.act, view.fault].join('-')
  return view.page
}

/** Draws the view into root, rebuilding only when the page changes; a click reports its item, or -1 for back. */
export function renderMenu(root: HTMLElement, view: MenuView, select: Select): void {
  const key = keyOf(view)
  let mounted = mounts.get(root)
  if (!mounted) listen(root)
  if (!mounted || mounted.key !== key || mounted.screen.parentNode !== root) {
    mounted = {key, select, screen: build(view)}
    mounts.set(root, mounted)
    root.replaceChildren(mounted.screen)
    patch(root, mounted.screen, view, true)
    return
  }
  mounted.select = select
  patch(root, mounted.screen, view, false)
}
