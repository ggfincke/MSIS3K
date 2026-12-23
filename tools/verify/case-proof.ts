// tools/verify/case-proof.ts
// bind each passing browser scenario to its actual artifacts and complete output tree

import {lstatSync, readFileSync, readdirSync, realpathSync} from 'node:fs'
import {join, relative, resolve} from 'node:path'
import {digest, hashFile} from './batch.ts'

type FileInfo = {sha256:string, bytes:number}

export async function inventory(path:string) {
  const base = resolve(path)
  if (realpathSync(base) !== base) throw Error('Expected a canonical input: '+base)
  const files:Record<string,FileInfo> = Object.create(null)
  async function visit(file:string) {
    const stat = lstatSync(file)
    if (stat.isDirectory()) {
      for (const item of readdirSync(file).sort()) await visit(join(file,item))
    } else if (stat.isFile()) {
      files[relative(base,file) || '.'] = {sha256:await hashFile(file),bytes:stat.size}
    } else throw Error('Unexpected link or special file: '+file)
  }
  await visit(base)
  if (!Object.keys(files).length) throw Error('Empty input: '+base)
  return files
}

export async function artifactDigest(path:string, exported=false) {
  const files = await inventory(path)
  if (exported) {
    const receipt = JSON.parse(readFileSync(join(path,'receipt.json'),'utf8'))
    if (receipt.format !== 'msis3-hfr-web-v1' || !receipt.files?.['play.ts'] ||
        !receipt.files['public/index.html'] || !receipt.files[receipt.archive] ||
        receipt.archive !== 'archives/'+files[receipt.archive]?.sha256+'.sb3') throw Error('Incomplete player export')
    for (const file of Object.keys(receipt.files)) {
      const actual = files[file], expected = receipt.files[file]
      if (!actual || actual.sha256 !== expected.sha256 || actual.bytes !== expected.bytes)
        throw Error('Changed export file: '+file)
    }
  }
  return digest(JSON.stringify(files))
}

export async function caseProof(folder:string,suite:string,id:string) {
  const files = await inventory(folder)
  const report = JSON.parse(readFileSync(join(folder,'report.json'),'utf8'))
  const result = suite==='player' ? report.cases : report.results
  const valid = report.schemaVersion===1 && Array.isArray(result) && result.length===1 &&
    (suite==='player' ? report.ok===true && result[0].id===id && result[0].ok===true &&
      result[0].instrumentationOk===true && result[0].checks?.length>0 &&
      result[0].checks.every((check:{ok:boolean})=>check.ok===true)
    : report.passed===true && report.status==='passed' && report.incomplete===false &&
      result[0].caseId===id && result[0].passed===true && result[0].status==='passed' &&
      !result[0].incomplete && files[id+'.json'] &&
      JSON.stringify(JSON.parse(readFileSync(join(folder,id+'.json'),'utf8')))===JSON.stringify(result[0]))
  if (!valid) throw Error('Incomplete or failed browser evidence for '+id)
  return digest(JSON.stringify(files))
}

export async function canReuseCase(dir:string, suite:string, id:string, identity:string) {
  try {
    const receipt = JSON.parse(readFileSync(join(dir,id+'.json'),'utf8'))
    if (receipt.status!=='passed' || receipt.identity!==identity || receipt.id!==id ||
        !/^[0-9a-f-]{36}$/.test(receipt.attempt)) return false
    return receipt.evidence === await caseProof(join(dir,receipt.attempt,id),suite,id)
  } catch {
    return false
  }
}
