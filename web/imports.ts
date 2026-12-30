// web/imports.ts
// open the player's own music, voice & sprite files for this session

import type {HfrAudio} from './audio.ts'
import {stages} from './maps.ts'
import type {Values} from './settings.ts'
import {openSoundtrack} from './soundtrack.ts'
import type {SpritesController} from './sprites.ts'

const ACT_TRACKS=stages.map(stage=>stage.musicId)

function filesFor(key:string) {
  const input=document.createElement('input')
  input.type='file'
  input.accept=key==='tracks'?'.bin':key==='sprites'?'image/png':'audio/*,.ogg,.wav,.mp3'
  input.multiple=key!=='tracks'
  return new Promise<File[]>(resolve=>{
    input.onchange=()=>resolve(Array.from(input.files??[]))
    input.oncancel=()=>resolve([])
    input.click()
  })
}

export function createImports(values:Values,audio:HfrAudio) {
  const packs=new Set<string>()
  let trackLoad=0
  let sprites:SpritesController|null=null, poses:File[]=[]

  /** Ask for a pack's files & use them. Returns what to tell the player, or nothing if they picked none. */
  async function open(key:string) {
    const files=await filesFor(key)
    if(!files.length) return ''
    if(key==='tracks') {
      const load=++trackLoad
      const tracks=await openSoundtrack(files[0])
      if(load!==trackLoad) return ''
      if(!ACT_TRACKS.some(id=>tracks.has(id))) throw Error('No matching act music in this package.')
      audio.setTracks(tracks)
      values.soundtrack='remastered'
    } else if(key==='voices') {
      await audio.setVoices(files)
      values.voicePack='custom'
    } else if(key==='sprites') {
      if(sprites) await sprites.importFiles(files)
      else poses=files
      values.characterStyle='custom'
    }
    packs.add(key)
    return key==='sprites'&&!sprites ? 'Your poses will load with the game.' : 'Local media loaded for this session.'
  }
  function available(option:string) {
    const [key,value]=option.split('=')
    if(value==='remastered'||value==='prototype') return packs.has('tracks')
    if(value==='custom') return packs.has(key==='characterStyle' ? 'sprites' : 'voices')
    return true
  }
  // poses need the game's own costumes, so any picked during the load go in here
  async function attach(loaded:SpritesController) {
    sprites=loaded
    if(poses.length) await loaded.importFiles(poses)
    poses=[]
  }
  return {open,available,attach}
}
