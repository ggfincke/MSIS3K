// web/settings.ts
// keep display and input preferences independent from native progress and optional media

import {stages,zones as campaign} from './maps.ts'

type Value = string | number | boolean
export type Values = Record<string,Value>
export type Row = {key:string, label:string, help:string, choices?:Value[], initial?:Value, binding?:boolean}
export type Group = {label:string, basic:Row[], more:Row[]}
const choice = (key:string,label:string,help:string,choices:Value[],initial=choices[0]):Row =>
  ({key,label,help,choices,initial})
const toggle = (key:string,label:string,help:string,initial=true) => choice(key,label,help,[true,false],initial)
const action = (key:string,label:string,help:string):Row => ({key,label,help})
const binding = (key:string,label:string,initial:Value):Row => ({
  key,label,initial,binding:true,help:key.endsWith('Boost')
    ? 'Jump + Special in air with 7 emeralds and 50 rings activates Super. Select to rebind. Escape cancels.'
    : 'Select to assign a new control. Escape cancels.'
})
const level = (key:string,label:string,help:string,initial:number) =>
  choice(key,label,help,[...new Set([...Array.from({length:21},(_,i)=>i*5),initial])].sort((a,b)=>a-b),initial)

export const zones = campaign.map(({id})=>id==='icecap' ? 'IceCap' :
  id.split('-').map(word=>word[0].toUpperCase()+word.slice(1)).join(' '))
// only carnival night, icecap & launch base have prototype variants in s3 a.i.r.
const tracks = stages.map(({stage,zone,shown,singleton,id})=>choice(
  'track'+String(stage).padStart(2,'0'),zones[zone-1]+(singleton?'':' '+shown),
  'Inherit the soundtrack or pick a local variant. Missing tracks use the original.',
  ['carnival-night','icecap','launch-base'].includes(id)
    ? ['inherit','original','remastered','prototype'] : ['inherit','original','remastered']))

export const groups:Group[] = [
  {label:'Display',basic:[
    choice('resolution','Resolution','Auto follows the window and display density. Higher settings use more GPU memory.',[0,720,1080,1440,2160]),
    action('fullscreen','Fullscreen','Switch between windowed and fullscreen. Escape leaves fullscreen.'),
    choice('frameCap','Frame limit','Display follows your screen. Caps limit rendering while game time runs at 60 ticks per second.',[0,60,75,90,120,144,165,180,240]),
    choice('scaling','Screen fit','Integer uses whole pixel multiples with borders. Fit uses all available space.',['fit','integer'])
  ],more:[
    choice('filter','Scaling filter','Choose how the browser scales the finished picture.',['sharp','smooth']),
    choice('scanlines','Scanlines','Add a faint line pattern over the game.',[0,10,20,30,40,50]),
    toggle('stats','Frame statistics','Show measured frame rate and frame timing.',false)
  ]},
  {label:'Graphics',basic:[
    choice('quality','World detail','Full draws backgrounds and effects. Low reduces drawing work.',['full','low']),
    toggle('smooth','Smooth motion','Blend positions between simulation ticks on faster displays.'),
    choice('characterStyle','Sonic style','Classic uses the alternate running sprites. Custom uses imported poses when available.',['original','classic','custom'])
  ],more:[
    toggle('trails','Boost trails','Draw streaks and rings while boosting.'),
    choice('palette','Sonic palette','Change the look of the character without changing gameplay.',['original','cool','warm']),
    choice('runCycle','Run animation','Override the running cycle independently of the selected style.',['auto','modern','classic']),
    action('sprites','Import Sonic poses','Select local PNGs named for matching costumes. Missing poses keep their original art.')
  ]},
  {label:'Audio',basic:[
    level('master','Master volume','Overall game audio level.',100),
    level('music','Music','Music volume during play. M toggles music.',95),
    level('sfx','Effects','Rings, springs and other sound effects.',32),
    level('voice','Voice','Volume of character lines.',46),
    choice('soundtrack','Soundtrack','Choose the original score or the imported S3 A.I.R. remaster.',['original','remastered']),
    choice('voicePack','Voice pack','Use the supplied Unleashed lines, local clips or silence.',['unleashed','custom','off'])
  ],more:[
    action('tracks','Import remaster','Open a local S3 A.I.R. audioremaster.bin. Music by SpinnRG.'),
    action('voices','Import voice clips','Select local audio named after the voice cues. Missing lines use Unleashed.'),
    choice('voiceFrequency','Voice frequency','How often eligible lines play.',[0,25,50,75,100],100),
    toggle('ducking','Lower music for voices','Soften the music while a line plays.',false),
    toggle('voiceJump','Jump lines','Play voice clips for jumps.'),
    toggle('voiceBoost','Boost lines','Play voice clips for boost.'),
    toggle('voiceHurt','Damage lines','Play voice clips when taking damage.'),
    toggle('voiceOther','Other lines','Play remaining voice cues, including results.'),
    ...tracks
  ]},
  {label:'Gameplay',basic:[
    choice('lead','Camera lead','Adjust how far the camera looks ahead while moving.',['standard','short','centered']),
    choice('hud','HUD','Show the minimal campaign HUD, a text readout or a clear view.',['minimal','compact','off']),
    toggle('timer','Show timer','Show the in-game clock. The level timer still runs when hidden.')
  ],more:[
    choice('fall','Falling camera','Choose how far the camera looks down during a fall.',['standard','short','off']),
    toggle('boost','Allow boost','Allow Sonic to boost on the ground and in the air. Some routes need it.'),
    toggle('score','Show score','Include score in the compact text readout.',false),
    toggle('speed','Show speed','Show absolute horizontal speed in pixels per tick.',false)
  ]},
  {label:'Controls',basic:[
    binding('keyJump','Jump and homing','KeyZ'),binding('keyBoost','Boost / Special','KeyX'),
    binding('keyPause','Pause','Enter'),toggle('controller','Gamepad','Enable gamepad controls during play. Menu controls stay available.'),
    binding('padJump','Gamepad jump',0),binding('padBoost','Gamepad boost / Special',2)
  ],more:[
    binding('keyUp','Look up','ArrowUp'),binding('keyDown','Roll and stomp','ArrowDown'),
    binding('keyLeft','Move left','ArrowLeft'),binding('keyRight','Move right','ArrowRight'),
    binding('padPause','Gamepad pause',9),
    choice('deadZone','Stick dead zone','Ignore small stick movements up to this threshold.',[10,15,20,25,30,40,50,60,70,80,90],50),
    toggle('vibration','Vibration','Vibrate on damage when the controller supports it.',false)
  ]},
  {label:'Accessibility',basic:[
    toggle('flash','Reduce flashes','Reduce boss hit, boost and HUD flashes.',false),
    toggle('shake','Camera shake','Allow in-game camera shake.'),
    toggle('autoPause','Auto pause','Pause during normal play when this tab loses focus.')
  ],more:[
    choice('contrast','Visibility','Adjust contrast or lower the brightness of the game picture.',['normal','high','dim']),
    toggle('captions','Cue captions','Display short text for supported audio cues.',false),
    toggle('reduced','Reduce menu motion','Limit movement on menu screens.',typeof matchMedia==='function' && matchMedia('(prefers-reduced-motion: reduce)').matches)
  ]}
]
const stored = groups.flatMap(group=>[...group.basic,...group.more]).filter(row=>row.initial!==undefined)
const key = 'msis3-player:hfr-v1'
export function validate(input:unknown):Values {
  const raw = input && typeof input==='object' ? input as Values : {}
  const result:Values = {character:[0,1,2,3].includes(Number(raw.character))?Number(raw.character):0}
  for(const row of stored) {
    const value = raw[row.key]
    const valid = row.binding ? (typeof row.initial==='string'
      ? typeof value==='string' && /^[A-Za-z][A-Za-z0-9]{0,30}$/.test(value)
      : typeof value==='number' && Number.isInteger(value) && value>=0 && value<64 && (value<12 || value>15))
      : row.choices!.includes(value)
    result[row.key] = valid ? value : row.initial!
  }
  for (const prefix of ['key','pad']) {
    const bindings = stored.filter(r=>r.binding && r.key.startsWith(prefix))
    if (new Set(bindings.map(r=>result[r.key])).size!==bindings.length) {
      for (const row of bindings) result[row.key]=row.initial!
    }
  }
  return result
}
export function loadSettings():Values {
  try {return validate(JSON.parse(localStorage.getItem(key)??'{}'))}
  catch {return validate({})}
}
export function saveSettings(settings:Values) {
  try {localStorage.setItem(key,JSON.stringify(settings)); return true}
  catch {return false}
}
