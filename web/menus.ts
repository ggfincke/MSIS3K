// web/menus.ts
// draw the hfr player's title, act, character, loading, pause & confirm menus from the state the parent passes in

import type {Flow, Page} from './flow.ts'
import {zones} from './settings.ts'

export interface MenuView {
  page: Page
  // the highlighted item on this page
  index: number
  // 1..12 in campaign order
  act: number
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

const zoneOf = (act: number): string => zones[(act - 1) >> 1] ?? ''
const actInZone = (act: number): number => (act - 1) % 2 + 1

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

function heading(label: string): HTMLElement {
  return el('header', 'mm-heading', el('h1', 'mm-heading-text', label), el('p', 'mm-heading-side'))
}

function titlePage(): HTMLElement[] {
  const logo = el('h1', 'mm-logo', el('span', 'mm-logo-modern', 'Modern'), el('span', 'mm-logo-sonic', 'Sonic'),
    el('span', 'mm-logo-game', 'in Sonic 3 & Knuckles'))
  return [el('div', 'mm-window', art('mm-landscape', 'loop')), logo,
    el('nav', 'mm-list mm-title-list', ...TITLE_ITEMS.map((label, index) => choice(label, index)))]
}

function actsPage(): HTMLElement[] {
  const rows = zones.map((zone, i) => {
    const row = el('div', 'mm-zone', el('span', 'mm-zone-label', zone))
    for (const j of [0, 1]) {
      const act = button('mm-act mm-item', 2*i+j, String(j+1))
      act.setAttribute('aria-label', zone+' Act '+(j+1))
      row.append(act)
    }
    return row
  })
  const preview = el('div', 'mm-preview', art('mm-scene', 'act-1'),
    el('p', 'mm-preview-zone'), el('p', 'mm-preview-act'))
  preview.setAttribute('aria-live', 'polite')
  return [heading('Act Select'), el('nav', 'mm-acts', ...rows), preview]
}

function charactersPage(): HTMLElement[] {
  const cards = CHARACTERS.map((name, index) => button('mm-character mm-item', index,
    el('span', 'mm-character-stage',
      ...(index === 0 ? [art('mm-partner', 'character-2')] : []),
      art('mm-character-art', 'character-'+index)),
    el('span', 'mm-character-name', name)))
  return [heading('Character'), el('nav', 'mm-characters', ...cards)]
}

function loadingPage(view: MenuView): HTMLElement[] {
  const meter = document.createElement('progress')
  meter.className = 'mm-meter'
  meter.max = 100
  meter.setAttribute('aria-label', 'Load progress')
  const strip = view.fault
    ? el('div', 'mm-strip', el('p', 'mm-fault', view.fault), choice('Retry', 0))
    : el('div', 'mm-strip', el('span', 'mm-strip-label'), meter, el('b', 'mm-percent'))
  strip.setAttribute('role', 'status')
  if (view.pick === 'code') return [art('mm-backdrop', 'loop'), strip]
  return [art('mm-backdrop', 'act-'+view.act), art('mm-card', 'card-'+view.act), strip]
}

function pausePage(): HTMLElement[] {
  const items = PAUSE_ITEMS.map((label, index) => choice(label, index, label === 'Restart' ? '-1 life' : ''))
  return [el('section', 'mm-pause', el('h1', 'mm-pause-title', 'Pause'), el('p', 'mm-pause-act'),
    el('nav', 'mm-list', ...items), el('p', 'mm-lives', 'Lives', el('b', 'mm-lives-count')))]
}

function confirmPage(action: MenuView['confirm']): HTMLElement[] {
  const restart = action === 'restart'
  return [el('section', 'mm-confirm', el('h1', 'mm-confirm-title', restart ? 'Restart act?' : 'Quit game?'),
    el('p', 'mm-confirm-text'),
    el('nav', 'mm-confirm-row', choice('Cancel', 0), choice(restart ? 'Restart' : 'Quit', 1)))]
}

function footer(page: MenuView['page']): HTMLElement {
  const prompt = (action: string, label: string): HTMLElement =>
    el('span', 'mm-prompt', el('kbd', 'mm-key mm-key-'+action), label)
  const bar = el('footer', 'mm-footer')
  if (page !== 'loading') bar.append(prompt('move', 'Move'), prompt('select', 'Select'))
  if (page !== 'title') {
    const label = page === 'pause' ? 'Resume' : page === 'confirm' ? 'Cancel' : 'Back'
    bar.append(button('mm-back', BACK, el('kbd', 'mm-key mm-key-back'), label))
  }
  return bar
}

function build(view: MenuView): HTMLElement {
  const content = {
    title: titlePage, acts: actsPage, characters: charactersPage, loading: () => loadingPage(view),
    pause: pausePage, confirm: () => confirmPage(view.confirm),
  }[view.page]()
  return el('div', 'mm-screen mm-page-'+view.page, ...content, footer(view.page))
}

function setText(screen: HTMLElement, selector: string, text: string): void {
  const node = screen.querySelector(selector)
  if (node && node.textContent !== text) node.textContent = text
}

// the parts that change while a page stays up, including the single shared preview
function patch(screen: HTMLElement, view: MenuView): void {
  for (const item of screen.querySelectorAll<HTMLElement>('.mm-item')) {
    const active = Number(item.dataset.index) === view.index
    item.classList.toggle('is-active', active)
    if (active) item.setAttribute('aria-current', 'true')
    else item.removeAttribute('aria-current')
  }
  const act = view.page === 'acts' && view.index >= 0 ? view.index + 1 : view.act
  const place = zoneOf(act)+' Act '+actInZone(act)
  const scene = screen.querySelector('.mm-scene'), source = './art/act-'+act+'.png'
  if (scene && scene.getAttribute('src') !== source) scene.setAttribute('src', source)
  setText(screen, '.mm-heading-side', view.page === 'acts' ? 'Zone '+String(Math.ceil(act/2)).padStart(2,'0') : place)
  setText(screen, '.mm-preview-zone', zoneOf(act))
  setText(screen, '.mm-preview-act', 'Act '+actInZone(act))
  setText(screen, '.mm-pause-act', place)
  setText(screen, '.mm-lives-count', '× '+view.lives)
  const cost = view.lives <= 1 ? 'This uses your last life and ends the game.' : 'This costs one life. You have '+view.lives+'.'
  setText(screen, '.mm-confirm-text', view.confirm === 'restart' ? cost : 'You will return to the title screen.')
  setText(screen, '.mm-strip-label', view.starting && view.percent === 100 ? 'Starting' : 'Loading')
  setText(screen, '.mm-percent', view.percent+'%')
  const meter = screen.querySelector('progress')
  if (meter) meter.value = view.percent
  screen.querySelector('.mm-back')?.toggleAttribute('hidden', view.starting)
  const keys = view.pad ? {move: 'D-Pad', select: 'A', back: 'B'} : {move: 'Arrows', select: 'Enter', back: 'Esc'}
  for (const [action, key] of Object.entries(keys)) setText(screen, '.mm-key-'+action, key)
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
    patch(mounted.screen, view)
    root.replaceChildren(mounted.screen)
    return
  }
  mounted.select = select
  patch(mounted.screen, view)
}
