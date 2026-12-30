// tools/media/flac-pins.mjs
// pin each catalog sound's flac bytes by the sha of the wav the build encodes

import {pythonEnv,toolkit} from '../core/toolkit-root.mjs'
import {readFile,writeFile,readdir,access,realpath} from 'node:fs/promises'
import {join,resolve,dirname,sep} from 'node:path'
import {isDeepStrictEqual,parseArgs} from 'node:util'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {availableParallelism} from 'node:os'
import {execFileSync} from 'node:child_process'
import {stereoPcm,dualMono,monoWav,flacOf,flacVersion,FLAC_FLAGS} from '../build/sound-encode.mjs'

// standalone refresh rewrites the installed pins. --campaign sk extends a copy at a new private path
// --check writes nothing & checks the installed pins unless given a candidate via --output
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..','..'),sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const OUT=join(root,'assets','flac-pins.json')
const pyEnv={...process.env,PYTHONNOUSERSITE:'1',PYTHONHASHSEED:'0',PYTHONPATH:''}
const isWav=bytes=>bytes.length>=12&&bytes.subarray(0,4).toString('ascii')==='RIFF'&&bytes.subarray(8,12).toString('ascii')==='WAVE'

function runPython(code,{args=[],input}={}) {
  return execFileSync('uv',['run','--no-project','--offline','--no-cache','--python','3.14','python','-B','-c',code,...args],
    {cwd:root,env:pyEnv,input,maxBuffer:2**24,encoding:input===undefined?'utf8':undefined,stdio:input===undefined?['ignore','pipe','inherit']:['pipe','ignore','inherit']})
}

async function destination(output,check) {
  if(output===undefined)return OUT
  const path=resolve(output)
  if(!path.endsWith('.json')||!['dev-docs','output'].some(dir=>path.startsWith(join(root,dir)+sep))
    ||await realpath(dirname(path))!==dirname(path)||check&&await realpath(path)!==path)
    throw new Error('Expected a private JSON path under dev-docs/ or output/ without links')
  return path
}

// the wavs a tier may hand the encoder for one intake sound: a dual-mono wav's left channel, else the wav as it is &,
// for true stereo, the laptop tier's channel mean (tools/build/build.mjs soundPlan)
export function formsOf(source) {
  const pcm=stereoPcm(source)
  if(!pcm)return [['as it is',source]]
  return dualMono(pcm)?[['mono, the left channel',monoWav(pcm,false)]]:[['as it is',source],['mono, the channel mean',monoWav(pcm,true)]]
}

// lock-scoped zones so standalone refresh stays within assets.lock.json's release format (e.g. v3's six zones)
export async function standaloneZones(rootDir=root) {
  const lock=JSON.parse(await readFile(join(rootDir,'assets.lock.json'),'utf8'))
  const groups=lock?.groups
  if(!lock||typeof lock!=='object'||Array.isArray(lock)||!groups||typeof groups!=='object'||Array.isArray(groups))
    throw new Error('Invalid assets.lock.json')
  const locked=new Set(Object.keys(groups).filter(key=>key.startsWith('zones/')).map(key=>key.slice('zones/'.length)))
  if(!locked.size)throw new Error('No zones in assets.lock.json')
  return (await readdir(join(rootDir,'zones'))).filter(name=>locked.has(name)).sort()
}

// pre-merge structural check of the installed pins (duplicate keys, schema, digests & forms) w/o inventing wavs;
// post-merge runs release.check_audio against the real supplied wav hashes
const installedSchemaCheck=`
import json, sys
from tools.assets import catalog, release

raw = sys.stdin.buffer.read()
doc = json.loads(raw.decode('utf-8'), object_pairs_hook=catalog.unique)
catalog.fields(doc, ('encoder', 'flags', 'pins'))
if type(doc['flags']) is not list or not all(isinstance(t, str) and t.strip() for t in [doc['encoder'], *doc['flags']]):
    raise ValueError('Invalid audio encoder or flags')
if not doc['flags'] or not isinstance(doc['pins'], dict) or not doc['pins']:
    raise ValueError('Empty audio flags or pins')
for wav, row in doc['pins'].items():
    catalog.fields(row, ('flac', 'form', 'sound'))
    catalog.digest(wav)
    catalog.digest(row['flac'])
    if not isinstance(row['sound'], str) or not row['sound'].strip() or row['form'] not in release.AUDIO_FORMS:
        raise ValueError(f"Invalid audio pin: {row['sound']!r}, {row['form']!r}")
`

// the release's own pin check against real supplied wav hashes (no synthetic entries derived from pins)
const releaseAudioCheck=`
import json, sys
from types import SimpleNamespace
from tools.assets import release

payload = json.loads(sys.stdin.buffer.read().decode('utf-8'))
raw = payload['raw'].encode('utf-8')
wavs = {f'{index}.wav': [0, digest] for index, digest in enumerate(payload['wavs'])}
release.check_audio({'audio': {release.AUDIO_PINS: [len(raw), ''], **wavs}}, SimpleNamespace(read_bytes=lambda *_: raw))
`

export async function installedPins(path) {
  let raw
  try {raw=await readFile(path)}
  catch(error) {if(error?.code==='ENOENT')return null;throw error}
  try {runPython(installedSchemaCheck,{input:raw})}
  catch {throw new Error('Refusing to rewrite '+path+', as its pins failed the release check above')}
  return JSON.parse(raw)
}

export function validatePins(text,suppliedWavs,label=OUT) {
  try {runPython(releaseAudioCheck,{input:Buffer.from(JSON.stringify({raw:text,wavs:[...suppliedWavs]}))})}
  catch {throw new Error('Refusing to write '+label+', as its pins failed the release check above')}
}

// discover non-locked zones' declared sounds (own wavs, optional catalogs & intake_audio.py) plus optional locked
// baseline pins from cache/assets, without requiring complete &K catalogs or scanning unused local rips
// * also lists every restored wav of the locked groups (compact included), as the release check counts them all
const supplementalInventory=`
import gzip, hashlib, json, sys, tarfile
from pathlib import Path

sys.path.insert(0, 'tools/media')
from tools.assets import catalog, library, release
# a runtime restore leaves out the preparation tables this reads & a local copy can be stale, w/ fields gone or of
# another type. they are optional here, so either way the reviewed effect lists below are skipped
try:
    import s3k_assets as lib
except (OSError, KeyError, TypeError, ValueError):
    lib = None

base = Path(sys.argv[1]).resolve()
locked = set(sys.argv[2:])
lock, indexes = catalog.descriptor(base)

# the release's own pins & the [size, sha256] its verified manifest gives their file, each None w/o its evidence
def load_orig():
    expected = None
    try:
        if lock['manifest'] is None:
            return None, None
        cache = base / 'cache' / 'assets'
        manifest_path = cache / (lock['manifest'] + '.json')
        if not library._verify_cached_entry(manifest_path, None, lock['manifest']):
            return None, None
        doc = catalog.validate(catalog.read(manifest_path), lock, {'audio': indexes['audio']})
        expected = doc['entries']['audio'].get(release.AUDIO_PINS)
        meta = doc['bundles']['audio']
        archive = cache / (meta['sha256'] + '.tar.zst')
        if not expected or not library._verify_cached_entry(archive, meta['size'], meta['sha256']):
            return None, expected
        with tarfile.open(archive, 'r|zst', stream=True) as stream:
            for item in stream:
                if item.name == release.AUDIO_PINS:
                    raw = stream.extractfile(item).read()
                    if [len(raw), hashlib.sha256(raw).hexdigest()] == expected:
                        return json.loads(raw.decode('utf-8'), object_pairs_hook=catalog.unique)['pins'], expected
                    break
    except Exception:
        pass
    return None, expected

def safe_wav(rel):
    try:
        target = catalog.safe(base, rel)
    except ValueError:
        return None
    return target if target.suffix == '.wav' and target.is_file() else None

def safe_audio(rel, zone_dir=None):
    target = safe_wav(rel)
    if target is None:
        return None
    allowed = [base / 'reference/s3k/sonic3-sfx/Sonic 3K', base / 'assets/engine/sounds', base / 'assets/player/sounds']
    if zone_dir is not None:
        allowed.append(zone_dir / 'assets/sounds')
    return rel if target.parent in allowed else None

shared_pairs, shared = set(), []
try:
    intake = lib.load_module(base / 'tools/media/prepare-engine-assets.py')
    for table in (intake.SK_EFFECTS, intake.CHARACTER_SFX, {'BA': 'char-flying', 'BB': 'char-fly-tired'}):
        for ident, name in table.items():
            if isinstance(name, (list, tuple)):
                name = name[0]
            rel = f'reference/s3k/sonic3-sfx/Sonic 3K/S3K_{ident}.wav'
            if (rel, name) not in shared_pairs and safe_audio(rel):
                shared_pairs.add((rel, name))
                shared.append({'path': rel, 'name': name})
except Exception:
    pass

zones = []
zones_dir = base / 'zones'
if zones_dir.is_dir():
    for folder in sorted(zones_dir.iterdir()):
        zone = folder.name
        if not folder.is_dir() or folder.is_symlink() or zone in locked:
            continue
        mf_path = folder / 'manifest.json'
        if mf_path.is_file():
            try:
                if json.loads(mf_path.read_text(encoding='utf-8')).get('zones'):
                    continue
            except Exception:
                pass
        own, declared, seen_own, seen_decl = [], [], set(), set()
        sounds_dir = folder / 'assets/sounds'
        if sounds_dir.is_dir() and not sounds_dir.is_symlink():
            for wav in sorted(sounds_dir.glob('*.wav')):
                rel = wav.relative_to(base).as_posix()
                if safe_audio(rel, folder) and (rel, wav.stem) not in seen_own:
                    seen_own.add((rel, wav.stem))
                    own.append({'path': rel, 'name': wav.stem})
        for cname in ('media-catalog.json.gz', 'media-catalog.json', 'polish-assets.json'):
            cp = folder / cname
            if not cp.is_file() or cp.is_symlink():
                continue
            try:
                raw = cp.read_bytes()
                doc = json.loads(gzip.decompress(raw) if cname.endswith('.gz') else raw)
                groups = [doc] + [v for k, v in doc.items() if k.startswith('act') and k[3:].isdigit() and isinstance(v, dict)]
                for grp in groups:
                    for row in grp.get('sounds', []):
                        if not isinstance(row, dict):
                            continue
                        p, nm = row.get('path'), row.get('name')
                        if not isinstance(p, str) or not isinstance(nm, str) or not safe_audio(p, folder):
                            continue
                        if p.startswith(f'zones/{zone}/'):
                            if (p, nm) not in seen_own:
                                seen_own.add((p, nm))
                                own.append({'path': p, 'name': nm})
                        elif (p, nm) not in shared_pairs and (p, nm) not in seen_decl:
                            seen_decl.add((p, nm))
                            declared.append({'path': p, 'name': nm})
            except Exception:
                pass
        ip = folder / 'intake/intake_audio.py'
        if ip.is_file() and not ip.is_symlink():
            try:
                mod = lib.load_module(ip)
                pairs = ([(ident, nm) for nm, ident in mod.required_effects().items()] if hasattr(mod, 'required_effects')
                         else [(ident, val[0] if isinstance(val, (list, tuple)) else val) for ident, val in getattr(mod, 'SFX', {}).items()])
                for ident, nm in pairs:
                    if not isinstance(ident, str) or not isinstance(nm, str):
                        continue
                    rel = f'reference/s3k/sonic3-sfx/Sonic 3K/S3K_{ident}.wav'
                    if (rel, nm) not in shared_pairs and safe_audio(rel, folder) and (rel, nm) not in seen_decl:
                        seen_decl.add((rel, nm))
                        declared.append({'path': rel, 'name': nm})
            except Exception:
                pass
        if own or declared:
            zones.append({'zone': zone, 'own': own, 'declared': declared})

supplied = [name for names in indexes.values() for name in names if safe_wav(name)]
orig, released = load_orig()
print(json.dumps({'orig': orig, 'released': released, 'shared': shared, 'zones': zones, 'supplied': supplied}))
`

export async function loadSupplemental(locked,rootDir=root) {
  const {orig,released,shared,zones,supplied}=JSON.parse(runPython(supplementalInventory,{args:[rootDir,...locked]}))
  const wavCache=new Map(),wavs=new Set()
  // only a file's own bytes prove a wav was supplied, never the hash an index or manifest gives it
  async function readWav(rel) {
    const bytes=await readFile(join(rootDir,rel)).catch(()=>null)
    if(!bytes||!isWav(bytes))return null
    wavs.add(sha(bytes))
    return bytes
  }
  async function wavForms(rel) {
    if(!wavCache.has(rel)) {
      const bytes=await readWav(rel)
      wavCache.set(rel,bytes?formsOf(bytes).map(([form,wav])=>[form,sha(wav)]):[])
    }
    return wavCache.get(rel)
  }
  async function expand(items,own) {
    const out=[]
    for(const {path,name} of items)for(const [form,key] of await wavForms(path))out.push({key,form,name,own})
    return out
  }
  for(const rel of supplied)await readWav(rel)
  const expandedZones=[]
  for(const {zone,own,declared} of zones)
    expandedZones.push({zone,entries:[...await expand(own,true),...await expand(declared,false)]})
  return {orig,released,wavs,supplemental:{zones:expandedZones,shared:await expand(shared,false)}}
}

// prefer the installed name, then the first catalog alias, independent of encoder completion order
export function collectPins(sounds,encoded,base={}) {
  const pins={...base},produced=[]
  for(const entry of sounds)for(const [key,pin] of encoded.get(entry)) {
    produced.push({key,form:pin.form,name:pin.sound})
    if(Object.hasOwn(pins,key)) {
      if(pins[key]?.flac!==pin.flac)throw new Error('Conflicting FLAC pin for '+entry.path+' ('+pin.form+')')
    } else pins[key]=pin
  }
  return {pins,produced}
}

// merge freshly encoded standalone pins w/ validated installed pins, keeping legitimate supplemental records
// * a retired key w/ a standalone label stays only when an installed supplemental zone owns it under that label
//   or it matches a comparable locked-release record; newly introduced standalone keys drop on undo
export function mergeInstalledPins({pins,produced,scoped,doc,supplemental,orig=null,encoder=flacVersion(),flags=FLAC_FLAGS,path=OUT}) {
  const installed=Object.entries(doc.pins)
  const same=installed.filter(([key])=>Object.hasOwn(pins,key)),rest=installed.filter(([key])=>!Object.hasOwn(pins,key))
  const isComparableOrig=(key,pin)=>orig?.[key]?.flac===pin.flac&&orig[key].sound===pin.sound
  const hasDistinct=installed.some(([,pin])=>!scoped.has(pin.sound))

  const zoneInstalled=({entries})=>entries.some(({key,name,own})=>{
    if(orig?.[key]||!Object.hasOwn(doc.pins,key))return false
    const pin=doc.pins[key]
    return !scoped.has(pin.sound)||!Object.hasOwn(pins,key)&&own&&pin.sound===name
  })
  const activeZones=(supplemental?.zones??[]).filter(zoneInstalled)
  const activeEntries=[...activeZones.flatMap(z=>z.entries),...(activeZones.length||hasDistinct?supplemental?.shared??[]:[])]
  // every form & name a current sound reaches each wav by, standalone or supplemental
  const reached=new Map()
  for(const {key,form,name} of [...produced,...activeEntries]) {
    if(!reached.has(key))reached.set(key,{forms:new Set(),names:new Set()})
    reached.get(key).forms.add(form)
    reached.get(key).names.add(name)
  }

  const extra=rest.filter(([key,pin])=>{
    if(!scoped.has(pin.sound))return true
    const sup=reached.get(key)
    return Boolean(sup&&(sup.names.has(pin.sound)||isComparableOrig(key,pin)))
  })
  if(extra.length&&(doc.encoder!==encoder||!isDeepStrictEqual(doc.flags,flags)||same.some(([key,pin])=>pin.flac!==pins[key].flac)))
    throw new Error('Refusing to carry '+extra.length+' additional pins in '+path+', as its encoder, flags or shared pins differ from '+encoder)

  // keep an existing record's name when its flac still holds; update only form if no active sound reaches the old form
  // * the locked release's name comes first once a sound reaches the wav by it, so edits undone in any order restore it
  for(const [key,fresh] of Object.entries(pins)) {
    const {forms,names}=reached.get(key),original=orig?.[key]
    const pin=[names.has(original?.sound)?original:null,doc.pins[key]].find(held=>held?.flac===fresh.flac)
    if(pin)pins[key]=forms.has(pin.form)||!scoped.has(pin.sound)?pin:{...pin,form:fresh.form}
  }
  for(const [key,pin] of extra)pins[key]=pin
  const dropped=rest.filter(([key])=>!Object.hasOwn(pins,key)).map(([,pin])=>pin.sound+' ('+pin.form+')')
  return {pins,dropped}
}

// w/o the cached archive, fresh standalone pins are the release's own when their whole file is the one its manifest
// lists, byte for byte. anything less proves no label
export function releasedPins(pins,released) {
  const text=formatPins(pins)
  return released&&Buffer.byteLength(text)===released[0]&&sha(text)===released[1]?JSON.parse(text).pins:null
}

// carry over the installed pins this refresh doesn't make (e.g. local &K pins during a v3 refresh)
export async function keepInstalled(pins,path,sounds,produced,suppliedWavs) {
  const doc=await installedPins(path)
  if(!doc)return
  const {orig,released,wavs,supplemental}=await loadSupplemental(await standaloneZones())
  for(const digest of wavs)suppliedWavs.add(digest)
  const scoped=new Set(sounds.map(entry=>entry.name))
  const {dropped}=mergeInstalledPins({pins,produced,scoped,doc,supplemental,orig:orig??releasedPins(pins,released),path})
  if(dropped.length)console.log('dropped '+dropped.length+' pins no local sound needs: '+dropped.join(', '))
}

// one pin per line, by wav sha, so a re-intaken sound diffs as its own lines
export function formatPins(pins,encoder=flacVersion(),flags=FLAC_FLAGS) {
  return '{\n"encoder":'+JSON.stringify(encoder)+',\n"flags":'+JSON.stringify(flags)+',\n"pins":{\n'+
    Object.keys(pins).sort().map(key=>JSON.stringify(key)+':'+JSON.stringify(pins[key])).join(',\n')+'\n}\n}\n'
}

// the standalone refresh asks each locked zone's compose for its complete intake
async function standaloneSounds() {
  const sounds=new Map()
  for(const name of await standaloneZones()) {
    const dir=join(root,'zones',name)
    if(!await access(join(dir,'index.py')).then(()=>true,()=>false)||JSON.parse(await readFile(join(dir,'manifest.json'),'utf8')).zones)continue
    const entries=execFileSync('uv',['run','engine/compose.py','--sounds',name],{env:pythonEnv,cwd:root,encoding:'utf8',maxBuffer:2**28})
    for(const entry of JSON.parse(entries))if(!sounds.has(entry.path))sounds.set(entry.path,entry)
  }
  return [...sounds.values()]
}

// use the intake's reviewed effect lists & rip verifier even before downstream catalogs exist.
// read the same flattened maps, player, characters & engine sounds as compose, without running a build
const skInventory=`
import json, os, sys
from pathlib import Path
sys.path.insert(0, 'tools/media')
import s3k_assets as lib
from engine.compose import load_twin
from engine.presentation import audio
from engine.zone_entry import load_zone_catalog
from tools.assets import catalog

intake = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
trial = os.environ['MSIS3_SK_INCOMPLETE_AUDIO'] == '1'
engine = catalog.read(intake.CATALOG)['sounds']
base = 'assets/flac-pins.json'
pinned = lib.pinned_hashes().get(base)
if pinned and catalog.sha(catalog.safe(lib.PROJECT, base)) != pinned:
    raise ValueError('Installed FLAC pins differ from the private release')

# use the release reader so duplicate keys cannot disappear before comparison
documents = {path: catalog.read(Path(path)) for path in set(sys.argv[1:])}
effects = {*intake.SK_EFFECTS, *intake.CHARACTER_SFX, 'BA', 'BB'}
names = {}
sounds = {}
sources = {}

def check_mushroom_hill(module, by_name):
    zone = load_twin('zones/mushroom-hill/world/audio').ZONE
    required = {*zone['effectNames'].values(), *audio.OWNED_EFFECTS.values(), *audio.WATCHED_EFFECTS.values(),
                *audio.CHARACTER_EFFECTS.values(), audio.BOOST_LOOP, *audio.STEP_NAMES, 'super-transform'}
    if missing := required.difference(by_name):
        raise ValueError(f'Missing Mushroom Hill effects: {sorted(missing)}')
    for name in module.TRACKS.values():
        path, recording = module._recording(name)
        module._check_seams(name, path, recording)
        start = recording['loopStart']
        for part, first, last in [(name + '-intro', 0, start), (name, start, start + recording['period'])]:
            row = by_name[part]
            if (row['recordingStartSample'], row['recordingEndSample'], row['recordingPcmSha256']) != (
                    first, last, recording['pcmSha256']):
                raise ValueError('Unexpected measured recording cut for ' + part)
            lib.check_recorded_music(row)

def collect(row, folder):
    path = catalog.safe(lib.PROJECT, row['path'])
    source = catalog.safe(lib.PROJECT, row['sourcePath'])
    if path.parent not in (lib.SFX, intake.SOUNDS, lib.PROJECT / 'assets/player/sounds', folder / 'assets/sounds'):
        raise ValueError(f'Unexpected sound path: {path}')
    if path.parent == lib.SFX:
        ident = row['soundTestId']
        if ident not in effects or source != path or path.name != f'S3K_{ident}.wav':
            raise ValueError(f'Unreviewed effect: {path}')
    if source.parent != lib.PROJECT / 'reference/mushroom-hill/audio':
        catalog.data_path('audio', row['sourcePath'])
    if source not in sources:
        sources[source] = catalog.sha(source)
    previous = sounds.setdefault(row['path'], row)
    if sources[source] != row['sourceSha256'] or previous['sha256'] != row['sha256']:
        raise ValueError(f'Changed or conflicting sound: {path}')

for zone in catalog.ZONES_SK:
    folder = lib.PROJECT / 'zones' / zone
    module = lib.load_module(folder / 'intake/intake_audio.py')
    effects.update(module.SFX)
    if zone == 'mushroom-hill':
        effects.update(module.object_effect_ids())
    else:
        for ident, name in module.SFX.items():
            names.setdefault(ident, name)
        files = ('media-catalog.json.gz', 'media-catalog.json', 'polish-assets.json')
        if trial and not any(path.name in files for path in folder.iterdir()):
            print('Incomplete trial, no catalog for ' + zone, file=sys.stderr)
            continue
    loaded = load_zone_catalog(folder, label=zone, gzip=True)
    entries = [*loaded['sounds'], *engine]
    by_name = audio.sk_sound_index(entries, catalog=loaded['catalog'])
    missing = audio._sk_missing_music(zone, by_name, ())
    if missing != loaded['catalog'].get('missingMusic', []):
        raise ValueError('Inconsistent missing music for ' + zone)
    if missing:
        print(f'Incomplete trial, missing music for {zone}: {missing}', file=sys.stderr)
    audio._sk_tracks(['act-complete', 'invincibility', *audio.JINGLES], by_name)
    if zone == 'mushroom-hill':
        check_mushroom_hill(module, by_name)
    else:
        audio._sk_effects(zone, by_name)
    for row in entries:
        collect(row, folder)

intake.verify_rips(sorted(effects))
for ident in sorted(effects):
    path = lib.SFX / f'S3K_{ident}.wav'
    key = lib.rel(path)
    if key not in sounds:
        sounds[key] = dict(name=names.get(ident, 'S3K_' + ident), path=key, sha256=catalog.sha(path))
print(json.dumps(dict(sounds=list(sounds.values()), documents=documents)))
`

function skInputs(out,{check,incomplete}) {
  const env={...process.env,PYTHONPATH:join(toolkit,'python'),PYTHONNOUSERSITE:'1',MSIS3_SK_INCOMPLETE_AUDIO:incomplete?'1':'0'}
  const paths=check?[OUT,out]:[OUT]
  return JSON.parse(execFileSync('uv',['run','--no-project','--offline','--no-cache','--python','3.14','python','-B','-c',skInventory,...paths],
    {cwd:root,env,encoding:'utf8',stdio:['ignore','pipe','inherit']}))
}

async function readPins(path,sk,inputs) {
  const doc=sk?inputs.documents[path]:JSON.parse(await readFile(path,'utf8'))
  if(sk&&(doc.encoder!==flacVersion()||!isDeepStrictEqual(doc.flags,FLAC_FLAGS)||!Object.keys(doc.pins).length))
    throw new Error('Expected nonempty pins for '+flacVersion()+' '+FLAC_FLAGS.join(' ')+' in '+path)
  return doc.pins
}

async function main() {
  const {values:{check,campaign,incomplete,output}}=parseArgs({options:{
    check:{type:'boolean'},campaign:{type:'string'},incomplete:{type:'boolean'},output:{type:'string'},
  }})
  const sk=campaign==='sk'
  const standalone=campaign===undefined&&!incomplete&&output===undefined&&process.argv.length===(check?3:2)
  if(!standalone&&(!sk||!check&&!output))
    throw new Error('Use node tools/media/flac-pins.mjs [--check] [--campaign sk [--incomplete] --output dev-docs/flac-pins.json]')

  const out=await destination(output,check),inputs=sk?skInputs(out,{check,incomplete}):null
  const base=sk?await readPins(OUT,sk,inputs):{}
  const sounds=sk?inputs.sounds:await standaloneSounds()
  const pending=[...sounds],encoded=new Map()
  async function worker() {
    for(let entry;(entry=pending.pop());) {
      const source=await readFile(join(root,entry.path))
      if(sha(source)!==entry.sha256)throw new Error('Sound intake changed '+entry.path)
      const forms=[]
      for(const [form,wav] of formsOf(source)) {
        const flac=sha(await flacOf(wav,entry.name+' ('+form+')'))
        forms.push([sha(wav),{flac,sound:entry.name,form}])
      }
      encoded.set(entry,forms)
    }
  }
  await Promise.all(Array.from({length:Math.min(8,availableParallelism())},worker))

  const {pins,produced}=collectPins(sounds,encoded,base)
  const suppliedWavs=new Set(sounds.map(entry=>entry.sha256))
  if(!sk&&!check)await keepInstalled(pins,out,sounds,produced,suppliedWavs)

  const text=formatPins(pins)
  if(!sk&&!check)validatePins(text,suppliedWavs,out)
  if(incomplete)console.log('Incomplete &K trial only')
  if(!check){
    await writeFile(out,text,sk?{flag:'wx'}:{})
    console.log('wrote '+out+' ('+Object.keys(pins).length+' pins, '+sounds.length+' sounds checked, '+flacVersion()+')')
  }
  else {
    const committed=await readPins(out,sk,inputs)
    const wrong=sk?[...new Set([...Object.keys(pins),...Object.keys(committed)])].filter(key=>!isDeepStrictEqual(pins[key],committed[key]))
      :Object.keys(pins).filter(key=>committed[key]?.flac!==pins[key].flac)
    for(const key of wrong) {
      const pin=pins[key]??committed[key]
      console.error((!committed[key]?'MISSING ':!pins[key]?'EXTRA ':'DIFFERS ')+pin.sound+' ('+pin.form+')')
    }
    console.log(wrong.length?wrong.length+' of '+Object.keys(pins).length+' pins differ under '+flacVersion():'all '+Object.keys(pins).length+' pins hold under '+flacVersion())
    process.exitCode=wrong.length?1:0
  }
}

async function isMain() {
  if(!process.argv[1])return false
  try {return await realpath(process.argv[1])===await realpath(fileURLToPath(import.meta.url))}
  catch {return resolve(process.argv[1])===fileURLToPath(import.meta.url)}
}

if(await isMain())await main()
