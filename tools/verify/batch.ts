// tools/verify/batch.ts
// keep independent attempts in one named batch and validate the baseline before starting expensive work

import {createHash} from 'node:crypto'
import {createReadStream, existsSync, lstatSync, mkdirSync, readFileSync, realpathSync, renameSync, writeFileSync} from 'node:fs'
import {basename, join, resolve} from 'node:path'
import {spawnSync} from 'node:child_process'
import {constants} from 'node:os'

export const digest = (bytes:Buffer|string) => createHash('sha256').update(bytes).digest('hex')
export async function hashFile(file:string) {
  const hash = createHash('sha256')
  for await (const part of createReadStream(file)) hash.update(part)
  return hash.digest('hex')
}

export function atomic(path:string, record:unknown) {
  const temp = path + '.' + process.pid + '.tmp'
  writeFileSync(temp, JSON.stringify(record,null,2)+'\n',{mode:0o600})
  renameSync(temp,path)
}

export function batchDir(out:string, id:string, resume:boolean) {
  if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(id)) throw Error('Invalid batch id')
  const base = resolve(out,'batches')
  mkdirSync(base,{recursive:true, mode:0o700})
  const dir = join(base,id)
  if (existsSync(dir)) {
    if (realpathSync(dir) !== dir || !lstatSync(dir).isDirectory()) throw Error('Unsafe batch directory')
    if (!resume) throw Error('Existing batch. Use --batch '+id+' --resume or choose another id')
  } else {
    if (resume) throw Error('Unknown batch '+id)
    mkdirSync(dir,{mode:0o700})
  }
  return dir
}

type Artifact = {zone:string,id:string,file:string,sha256:string,certification:{finalSha256:string}}
export async function checkBaseline(folder:string, profiles:string[]) {
  const raw = readFileSync(join(folder,'working-inputs.json'))
  const {artifacts,head,dirty} = JSON.parse(raw.toString()) as {artifacts:Artifact[],head:string,dirty:boolean}
  const lines = readFileSync(join(folder,'shas.txt'),'utf8').trim().split('\n')
  const required = new Set(profiles)
  const names = new Set<string>()
  if (!head || artifacts.length !== lines.length) throw Error('Incomplete freeze')
  for (const item of artifacts) {
    const key = item.zone+'/'+item.id
    if (names.has(key) || basename(item.file) !== item.file ||
        item.file !== item.zone+'-'+item.id+'-'+item.sha256.slice(0,12)+'.sb3' || !/^[a-f0-9]{64}$/.test(item.sha256) ||
        item.certification?.finalSha256 !== item.sha256 || !lines.includes(item.sha256+'  '+item.file)) {
      throw Error('Inconsistent baseline for '+key)
    }
    names.add(key)
    if (!required.delete(key)) continue
    const file = join(folder,'archives',item.file)
    if (!lstatSync(file).isFile() || await hashFile(file) !== item.sha256) throw Error('Bad baseline bytes for '+key)
  }
  if (required.size) throw Error('Missing baseline profiles: '+[...required].join(', '))
  return {head,dirty,digest:digest(raw)}
}

export function runTool(script:string,args:string[]) {
  const deadline = Number(process.env.MSIS3_DEADLINE_MS)
  if (!Number.isFinite(deadline)) throw Error('No workload deadline')
  if (deadline <= Date.now()+5000) process.exit(124)
  const child = spawnSync(process.execPath,[script,...args],{stdio:'inherit'})
  if (child.error) throw child.error
  if (child.status !== 0) process.exit(child.status ?? (child.signal ? 128+constants.signals[child.signal] : 1))
}
