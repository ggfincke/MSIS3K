// web/player.ts
// put the title on screen & start loading the campaign behind it

import {createPlayer,type CampaignFile} from './loader.ts'
import {startSession} from './session.ts'
import './player.css'
import './menus.css'
import './options.css'

declare const __CAMPAIGN__: CampaignFile

async function boot() {
  if(!window.isSecureContext) throw Error('Open this player over HTTPS or localhost.')
  startSession(await createPlayer(document.getElementById('app')!),__CAMPAIGN__)
}

boot().catch(error=>{
  console.error(error)
  const notice=document.getElementById('notice')!
  notice.textContent=error.message || 'Unable to start the player.'
  notice.hidden=false
})
