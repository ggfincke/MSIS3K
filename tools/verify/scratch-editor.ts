// tools/verify/scratch-editor.ts
// toolkit schema/graph/round-trip admission and offline scratch-blocks editor mount, move edit, save and clean reopen

import {readFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {ARCHIVE_LIMITS, RESOURCE_PROFILE} from '../core/limits.mjs'
import {evaluation, ir, media} from '../core/toolkit.mjs'
import {toolkit} from '../core/toolkit-root.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'
import {exportVmSb3, hasScratchBlocks, openRuntimeSession, packageVersion, STOCK_LIBS, type ExportedSb3Info} from './scratch-browser.ts'
import {closeSkSession, inspectSkArchiveStructure, verifySkReopen} from './scratch-sk.ts'
import {
  COMPACT_ASSET_LIMIT, COMPACT_SAVE_LIMIT, HYDROCITY_ASSET_LIMIT, HYDROCITY_SAVE_LIMIT, SK_SIMULATION_SPRITE,
  inspectArchiveStatic, resolveHydrocityInput, sha256, type CaseResult, type CaseRunContext, type CaseTarget,
  type CliOptions,
} from './scratch-types.ts'

const require = createRequire(join(toolkit, 'package.json'))
const JSZip = require('jszip')

async function unpackGraph(archivePath: string, spriteName: string) {
  const bytes = await readFile(archivePath)
  const zip = await JSZip.loadAsync(bytes)
  const text: string = await zip.file('project.json').async('string')
  const project = JSON.parse(text)
  const target = project.targets.find((item: any) => item.name === spriteName)
    ?? project.targets.find((item: any) => !item.isStage && Object.keys(item.blocks ?? {}).length > 0)
  if (!target) throw new Error('No scripted target found in ' + archivePath)
  const scripts = Object.values<any>(target.blocks).filter(b => b.topLevel).length
  return {
    project,
    sprite: target.name as string,
    sha256: sha256(bytes),
    archiveBytes: bytes.length,
    projectBytes: Buffer.byteLength(text),
    blocks: Object.keys(target.blocks).length,
    scripts,
  }
}

function projectGraphSnapshot(project: any) {
  return project.targets.map(({name, blocks, comments, variables, broadcasts, lists}: any) =>
    ({name, blocks, comments, variables, broadcasts, lists}))
}

async function runToolkitStaticGraphCheck(archivePath: string, target: CaseTarget) {
  const bytes = await readFile(archivePath)
  const isCompact = target === 'compact' || target === 'sk'
  const profile = isCompact ? 'compact-media' : RESOURCE_PROFILE
  const limits = isCompact ? media.resourceProfileV1('compact-media').archiveDefaults : ARCHIVE_LIMITS

  const admitted = await media.admitSb3ForEdit(bytes, {limits, resourceProfile: profile})
  const inspected = await evaluation.inspectSelectedProjectFromAdmittedSb3(bytes, admitted.archive, {turboWarpOnly: false})
  const roundTrip = await ir.roundTripAdmittedSb3(bytes, admitted.archive, {limits})

  const project = JSON.parse(admitted.archive.projectJsonText)
  const extensionProblems = scratchExtensionProblems(project)
  const idRefIssues = typeof ir.verifyProjectIdReferences === 'function' ? ir.verifyProjectIdReferences(project) : []
  const toolboxClashes = (project.targets ?? []).flatMap((t: any) =>
    ['blocks', 'variables', 'lists', 'broadcasts', 'comments'].flatMap(kind =>
      Object.keys(t[kind] ?? {})
        .filter(id => ir.RESERVED_TOOLBOX_BLOCK_IDS.has(id))
        .map(id => `${t.name} ${kind} ${id}`),
    ),
  )

  return {
    profile,
    canRun: Boolean(inspected.canRun),
    stages: inspected.stages,
    staticCounts: inspected.static?.counts ?? null,
    roundTrip: roundTrip.result,
    extensionProblems,
    idRefIssueCount: idRefIssues.length,
    toolboxClashes,
    passed: Boolean(inspected.canRun)
      && inspected.stages?.schema !== 'failed'
      && inspected.stages?.graph !== 'failed'
      && (inspected.static?.counts?.error ?? 0) === 0
      && Boolean(roundTrip.result?.lossless)
      && Boolean(roundTrip.result?.contentExact)
      && extensionProblems.length === 0
      && idRefIssues.length === 0
      && toolboxClashes.length === 0,
  }
}

// mount sprite in offline scratch-blocks + stock scratch-vm and verify block graph fidelity
async function inspectInEditorBrowser(
  archivePath: string, sprite: string, gl: CliOptions['gl'], ctx?: CaseRunContext, campaign = false,
) {
  ctx?.throwIfAborted()
  const unpacked = await unpackGraph(archivePath, sprite)
  const session = await openRuntimeSession({mode: 'editor', archivePath, gl, ctx})
  try {
    const load = await session.page.evaluate(async () => {
      const w = window as any
      const pick = (lib: any, key: string) => (typeof lib === 'function' ? lib : lib[key] ?? lib.default)
      const vm = (w.vm = new (pick(w.VirtualMachine, 'VirtualMachine'))())
      const renderer = (w.renderer = new (pick(w.ScratchRender, 'ScratchRender'))(document.querySelector('canvas')))
      vm.attachRenderer(renderer)
      vm.attachStorage(new (pick(w.ScratchStorage, 'ScratchStorage'))())
      vm.attachAudioEngine(new (pick(w.StockAudio, 'AudioEngine'))())
      vm.attachV2BitmapAdapter(new w.ScratchSVGRenderer.BitmapAdapter())
      vm.setCompatibilityMode(true)
      const bytes = await (await fetch('/project.sb3')).arrayBuffer()
      const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
      const archiveSha = Array.from(digest, n => n.toString(16).padStart(2, '0')).join('')
      const t0 = performance.now()
      await vm.loadProject(bytes)
      const loadMs = performance.now() - t0
      const targets = vm.runtime.targets.filter((t: any) => t.isOriginal)
      const broken = targets.flatMap((t: any) =>
        [...t.sprite.costumes, ...t.sprite.sounds]
          .filter((a: any) => a.broken || !a.asset || (a.skinId == null && a.soundId == null))
          .map((a: any) => `${t.getName()}/${a.name}`),
      )
      return {sha256: archiveSha, loadMs, targets: targets.length, broken, contextLost: renderer.gl.isContextLost()}
    })

    const mounted = await session.page.evaluate(async (spriteName: string) => {
      const {vm, S} = window as any
      S.ScratchMsgs.setLocale('en')
      const cloneOptions = [['myself', '_myself_'], ...vm.runtime.targets.filter((t: any) => !t.isStage).map((t: any) => [t.getName(), t.getName()])]
      S.Blocks.control_create_clone_of_menu = {
        init() {
          this.jsonInit({
            message0: '%1',
            args0: [{type: 'field_dropdown', name: 'CLONE_OPTION', options: cloneOptions}],
            extensions: ['colours_control', 'output_string'],
          })
        },
      }
      for (const block of vm.runtime.getBlocksJSON().filter((b: any) => b.type?.startsWith('pen_'))) {
        S.Blocks[block.type] = {init() { this.jsonInit(block) }}
      }
      const colours: Record<string, [string, string, string]> = {
        control: ['#FFAB19', '#EC9C13', '#CF8B17'], data: ['#FF8C1A', '#FF8000', '#DB6E00'],
        data_lists: ['#FF661A', '#FF5500', '#E64D00'], operators: ['#59C059', '#46B946', '#389438'],
        motion: ['#4C97FF', '#4280D7', '#3373CC'], looks: ['#9966FF', '#855CD6', '#774DCB'],
        more: ['#FF6680', '#FF4D6A', '#FF3355'], textField: ['#FFFFFF', '#FFFFFF', '#FFFFFF'],
        event: ['#FFBF00', '#E6AC00', '#CC9900'], sensing: ['#5CB1D6', '#47A8D1', '#2E8EB8'],
      }
      const blockStyles = Object.fromEntries(Object.entries(colours).map(([name, tones]) =>
        [name, {colourPrimary: tones[0], colourSecondary: tones[1], colourTertiary: tones[2]}]))
      const theme = S.Theme.defineTheme('inspection', {base: S.Themes.Classic, blockStyles})
      const ws = ((window as any).ws = S.inject(document.querySelector('#editor'), {
        theme, media: '/media/', sounds: false, comments: true, trashcan: false,
        zoom: {controls: false, wheel: true, startScale: 1},
        move: {scrollbars: true, drag: true, wheel: true},
      }))

      const target = vm.runtime.targets.find((t: any) => t.getName() === spriteName)
      if (!target) throw new Error('Editor sprite missing: ' + spriteName)
      // scratch-gui supplies the costume menu when it mounts looks blocks
      const costumes = target.sprite.costumes.map((c: any) => [c.name, c.name])
      S.Blocks.looks_costume = {
        init() {
          this.jsonInit({
            message0: '%1',
            args0: [{type: 'field_dropdown', name: 'COSTUME', options: costumes}],
            extensions: ['colours_looks', 'output_string'],
          })
        },
      }
      vm.setEditingTarget(vm.runtime.getTargetForStage().id)
      let xml = ''
      vm.once('workspaceUpdate', (ev: any) => { xml = ev.xml })
      const t0 = performance.now()
      vm.setEditingTarget(target.id)
      if (vm.editingTarget !== target || !xml) throw new Error('Target selection produced no workspace XML')
      const dom = S.utils.xml.textToDom(xml)
      S.Events.disable()
      try {
        S.clearWorkspaceAndLoadFromXml(dom, ws)
      } finally {
        S.Events.enable()
      }
      await S.renderManagement.finishQueuedRenders()
      await new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done())))
      ws.addChangeListener(vm.blockListener)
      const mountMs = performance.now() - t0

      // inspect mounted block graph against vm target blocks
      const blocks = target.blocks._blocks
      const hidden = new Set<string>()
      for (const b of Object.values<any>(blocks)) {
        for (const input of Object.values<any>(b.inputs ?? {})) {
          if (input.shadow && input.shadow !== input.block) hidden.add(input.shadow)
        }
      }
      const missing: string[] = []
      const wrongEdges: unknown[] = []
      const wrongFields: unknown[] = []
      const missingArguments: unknown[] = []
      for (const [id, b] of Object.entries<any>(blocks)) {
        if (hidden.has(id)) continue
        const cur = ws.getBlockById(id)
        if (!cur) {
          missing.push(id)
          continue
        }
        if (
          cur.type !== b.opcode
          || (cur.getParent()?.id ?? null) !== (b.parent ?? null)
          || (cur.getNextBlock()?.id ?? null) !== (b.next ?? null)
        ) {
          wrongEdges.push([id, b.opcode])
        }
        for (const input of Object.values<any>(b.inputs ?? {})) {
          if (input.block && cur.getInputTargetBlock(input.name)?.id !== input.block) {
            wrongEdges.push([id, input.name])
          }
        }
        for (const field of Object.values<any>(b.fields ?? {})) {
          if (field.id && cur.getFieldValue(field.name) !== field.id) {
            wrongFields.push([id, field.name, field.id, cur.getFieldValue(field.name)])
          }
        }
        if (b.opcode === 'procedures_prototype') {
          const names = JSON.parse(b.mutation.argumentnames ?? '[]')
          JSON.parse(b.mutation.argumentids ?? '[]').forEach((key: string, idx: number) => {
            const arg = cur.getInputTargetBlock(key)
            if (arg?.getFieldValue('VALUE') !== names[idx]) missingArguments.push([id, key, names[idx]])
          })
        }
      }

      const allMounted = ws.getAllBlocks(false)
      const unrendered: string[] = []
      for (const block of allMounted) {
        const path = block.getSvgRoot()?.querySelector(':scope > path')
        const rect = path?.getBoundingClientRect()
        if (!path?.isConnected || !rect?.width || !rect.height) unrendered.push(block.id)
      }
      const missingBlockComments = Object.values<any>(target.comments)
        .filter(c => c.blockId && !ws.getBlockById(c.blockId)?.getCommentText())
        .map(c => c.id)
      const extras = allMounted.filter((b: any) => !Object.hasOwn(blocks, b.id))
      const unexpectedBlocks = extras
        .filter((b: any) => b.getParent()?.type !== 'procedures_prototype' || !b.type.startsWith('argument_reporter_'))
        .map((b: any) => [b.id, b.type])
      const vmScripts = target.blocks.getScripts()
      const missingScripts = vmScripts.filter((id: string) => !ws.getBlockById(id) || ws.getBlockById(id).getParent())

      const topBlocks = ws.getTopBlocks(false).map((block: any) => {
        const {x, y} = block.getRelativeToSurfaceXY()
        const rect = block.getSvgRoot().getBoundingClientRect()
        const name = blocks[blocks[block.id]?.inputs?.custom_block?.block]?.mutation?.proccode ?? block.type
        return {id: block.id, name, x, y, width: rect.width, height: rect.height}
      })
      const zeroAreaScripts = topBlocks.filter((r: any) => !r.width || !r.height).map((r: any) => r.id)
      const vmJson = vm.toJSON()

      return {
        mountMs,
        zoom: ws.scale,
        xmlBytes: new TextEncoder().encode(xml).length,
        vmBlocks: Object.keys(blocks).length,
        hiddenShadows: hidden.size,
        mounted: allMounted.length,
        regeneratedArguments: extras.length - unexpectedBlocks.length,
        scripts: vmScripts.length,
        mountedScripts: topBlocks.length,
        missing,
        missingScripts,
        wrongEdges,
        wrongFields,
        unexpectedBlocks,
        missingArguments,
        unrendered,
        missingBlockComments,
        zeroAreaScripts,
        topBlocks,
        vmJsonBytes: new TextEncoder().encode(vmJson).length,
        vmJson,
      }
    }, unpacked.sprite)

    const parsedVm = JSON.parse(mounted.vmJson)
    const sourceBlocks = unpacked.project.targets.find((t: any) => t.name === unpacked.sprite).blocks
    const loadedIds = new Set(Object.keys(parsedVm.targets.find((t: any) => t.name === unpacked.sprite).blocks))
    const removedOutsidePrototypes = Object.keys(sourceBlocks)
      .filter(id => !loadedIds.has(id))
      .filter(id => sourceBlocks[sourceBlocks[id]?.parent]?.opcode !== 'procedures_prototype')

    const mountHealthy = load.sha256 === unpacked.sha256
      && load.broken.length === 0
      && !load.contextLost
      && mounted.zoom === 1
      && mounted.mountedScripts === unpacked.scripts
      && mounted.mounted === mounted.vmBlocks - mounted.hiddenShadows + mounted.regeneratedArguments
      && ![
        mounted.missing, mounted.missingScripts, mounted.wrongEdges, mounted.wrongFields,
        mounted.unexpectedBlocks, mounted.missingArguments, mounted.unrendered,
        mounted.missingBlockComments, mounted.zeroAreaScripts, removedOutsidePrototypes,
      ].some(list => list.length > 0)

    return {
      session,
      unpacked,
      load,
      mounted: {...mounted, vmJson: undefined},
      parsedVm,
      removedOutsidePrototypes,
      mountHealthy,
    }
  } catch (error) {
    if (campaign) {
      await closeSkSession(session, ctx)
      const message = error instanceof Error ? error.message : String(error)
      throw Error([message, ...session.errors, ...session.unexpected].join('\n'), {cause: error})
    }
    await session.close()
    throw error
  }
}

async function runEditorGraphCase(
  caseId: string,
  target: CaseTarget,
  archivePath: string,
  preferredSprite: string,
  saveLimit: number,
  assetLimit: number,
  opts: CliOptions,
  ctx?: CaseRunContext,
): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit, assetLimit, strictAssetLt: target === 'compact' || target === 'sk',
  })
  ctx?.throwIfAborted()
  const toolkitCheck = await runToolkitStaticGraphCheck(archivePath, target)
  ctx?.throwIfAborted()

  if (!hasScratchBlocks()) {
    return {
      caseId,
      target,
      engine: 'editor',
      status: 'incomplete',
      passed: false,
      incomplete: true,
      durationMs: Date.now() - started,
      saveLimit,
      assetLimit,
      archive: archivePath,
      archiveSha256: staticInfo.sha256,
      errors: ['scratch-blocks package not installed in toolkit node_modules'],
      checks: {staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit, toolkitGraphPassed: toolkitCheck.passed, scratchBlocksAvailable: false},
      evidence: {staticInfo, toolkitCheck},
    }
  }

  const versions = Object.fromEntries(
    [...STOCK_LIBS.map(lib => '@scratch/' + lib), 'scratch-blocks', 'blockly'].map(pkg => [pkg, packageVersion(pkg)]),
  )
  const editedPath = join(opts.out, caseId, 'edited.sb3')
  const errors: string[] = []

  // phase 1: mount in scratch-blocks, move one top-level script via editor listener, save edited.sb3
  const initial = await inspectInEditorBrowser(archivePath, preferredSprite, opts.gl, ctx, target === 'sk')
  let moveResult: any
  let changedProject: any
  let saveExport: any
  let movedId = ''
  let expectedPos: [number, number] = [0, 0]
  let onlyMovedTarget = false
  try {
    const flagRow = initial.mounted.topBlocks.find((r: any) => r.name === 'event_whenflagclicked') ?? initial.mounted.topBlocks[0]
    if (!flagRow) throw new Error('No top-level script available for editor move check')
    movedId = flagRow.id
    moveResult = await initial.session.page.evaluate(async (blockId: string) => {
      const {vm, ws, S} = window as any
      const block = ws.getBlockById(blockId)
      const current = vm.editingTarget.blocks.getBlock(blockId)
      const before = [current.x, current.y]
      const moved = new Promise<void>((done, fail) => {
        const timer = setTimeout(() => fail(new Error('No scratch-blocks move event received')), 15_000)
        const listener = (ev: any) => {
          if (ev.type !== 'move' || ev.blockId !== blockId) return
          clearTimeout(timer)
          ws.removeChangeListener(listener)
          done()
        }
        ws.addChangeListener(listener)
      })
      block.moveBy(48, 24)
      await moved
      await S.renderManagement.finishQueuedRenders()
      await new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done())))
      const pos = block.getRelativeToSurfaceXY()
      return {id: blockId, before, after: [current.x, current.y], workspace: [pos.x, pos.y], vmJson: vm.toJSON()}
    }, movedId)

    changedProject = JSON.parse(moveResult.vmJson)
    const expectedBase = structuredClone(initial.parsedVm)
    const editedBlock = expectedBase.targets.find((t: any) => t.name === initial.unpacked.sprite).blocks[movedId]
    editedBlock.x += 48
    editedBlock.y += 24
    expectedPos = [editedBlock.x, editedBlock.y]
    onlyMovedTarget = isDeepStrictEqual(moveResult.after, expectedPos)
      && isDeepStrictEqual(moveResult.workspace, expectedPos)
      && isDeepStrictEqual(projectGraphSnapshot(expectedBase), projectGraphSnapshot(changedProject))
    saveExport = await exportVmSb3(initial.session, editedPath, 'window.vm', ctx)
  } finally {
    if (target === 'sk') await closeSkSession(initial.session, ctx)
    errors.push(...initial.session.errors, ...initial.session.unexpected.map(u => 'initial unexpected: ' + u))
    if (target !== 'sk') await initial.session.close()
  }

  ctx?.throwIfAborted()
  // phase 2: reopen actual saved edited.sb3 in a brand-new clean editor browser session
  let reopened
  let reopenedPosMatch = false
  let savedGraphMatch = false
  let reopenedGraphMatch = false
  try {
    reopened = await inspectInEditorBrowser(editedPath, initial.unpacked.sprite, opts.gl, ctx, target === 'sk')
    const afterRow = reopened.mounted.topBlocks.find((r: any) => r.id === movedId)
    reopenedPosMatch = isDeepStrictEqual([afterRow?.x, afterRow?.y], expectedPos)
    savedGraphMatch = isDeepStrictEqual(projectGraphSnapshot(changedProject), projectGraphSnapshot(reopened.unpacked.project))
    reopenedGraphMatch = isDeepStrictEqual(projectGraphSnapshot(changedProject), projectGraphSnapshot(reopened.parsedVm))
  } catch (error) {
    if (target !== 'sk') throw error
    ctx?.throwIfAborted()
    errors.push('Edited project mount: ' + (error instanceof Error ? error.message : String(error)))
  } finally {
    if (reopened) {
      if (target === 'sk') await closeSkSession(reopened.session, ctx)
      errors.push(...reopened.session.errors, ...reopened.session.unexpected.map(u => 'reopened unexpected: ' + u))
      if (target !== 'sk') await reopened.session.close()
    }
  }

  const checks: Record<string, boolean> = {
    staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
    toolkitGraphPassed: toolkitCheck.passed,
    initialMountHealthy: initial.mountHealthy,
    onlyMovedScriptChanged: onlyMovedTarget,
    savedUnderLimit: saveExport.vmJsonBytes <= saveLimit && saveExport.jsonExactMatch,
    reopenedMountHealthy: reopened?.mountHealthy ?? false,
    savedGraphExact: savedGraphMatch,
    reopenedGraphExact: reopenedGraphMatch,
    reopenedPositionPreserved: reopenedPosMatch,
    cleanBrowser: errors.length === 0,
  }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId,
    target,
    engine: 'editor',
    status: passed ? 'passed' : 'failed',
    passed,
    incomplete: false,
    durationMs: Date.now() - started,
    saveLimit,
    assetLimit,
    archive: archivePath,
    archiveSha256: staticInfo.sha256,
    errors,
    checks,
    evidence: {
      sprite: initial.unpacked.sprite,
      versions,
      staticInfo,
      toolkitCheck,
      initialLoad: initial.load,
      initialGraph: {
        vmBlocks: initial.mounted.vmBlocks,
        mounted: initial.mounted.mounted,
        scripts: initial.mounted.scripts,
        mountedScripts: initial.mounted.mountedScripts,
        missing: initial.mounted.missing.length,
        wrongEdges: initial.mounted.wrongEdges.length,
        wrongFields: initial.mounted.wrongFields.length,
        unrendered: initial.mounted.unrendered.length,
        removedOutsidePrototypes: initial.removedOutsidePrototypes.length,
      },
      edit: {id: movedId, before: moveResult.before, after: moveResult.after, expected: expectedPos},
      saveExport,
      reopenedLoad: reopened?.load ?? null,
      reopenedGraph: !reopened ? null : {
        vmBlocks: reopened.mounted.vmBlocks,
        mounted: reopened.mounted.mounted,
        scripts: reopened.mounted.scripts,
        mountedScripts: reopened.mounted.mountedScripts,
        missing: reopened.mounted.missing.length,
        wrongEdges: reopened.mounted.wrongEdges.length,
        wrongFields: reopened.mounted.wrongFields.length,
        unrendered: reopened.mounted.unrendered.length,
        removedOutsidePrototypes: reopened.removedOutsidePrototypes.length,
      },
    },
  }
}

export async function runCompactEditorGraph(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  return runEditorGraphCase(
    'compact-editor-graph', 'compact', resolve(opts.compact!), 'Campaign Simulation',
    COMPACT_SAVE_LIMIT, COMPACT_ASSET_LIMIT, opts, ctx,
  )
}

export async function runHydrocityEditorGraph(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const {archivePath} = await resolveHydrocityInput(opts.hydrocity!)
  return runEditorGraphCase(
    'hydrocity-editor-graph', 'hydrocity', archivePath, 'Hydrocity Simulation',
    HYDROCITY_SAVE_LIMIT, HYDROCITY_ASSET_LIMIT, opts, ctx,
  )
}

export async function runSkEditorGraph(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  const archivePath = resolve(opts.compact!)
  const structure = await inspectSkArchiveStructure(archivePath, opts)
  const simSprite = structure.simulationSprite ?? SK_SIMULATION_SPRITE
  const result = await runEditorGraphCase(
    'sk-editor-graph', 'sk', archivePath, simSprite,
    COMPACT_SAVE_LIMIT, COMPACT_ASSET_LIMIT, opts, ctx,
  )
  if (result.incomplete) {
    return {
      ...result,
      durationMs: Date.now() - started,
      checks: {...result.checks, archiveStructureValid: structure.passed},
      evidence: {...result.evidence, structure},
    }
  }

  const edited = await verifySkReopen(opts, structure, result.evidence.saveExport as ExportedSb3Info, ctx)
  result.errors.push(...edited.errors)

  // also mount the ported &k characters sprite in offline scratch-blocks to verify its block graph
  let charactersGraph: Record<string, unknown> | null = null
  let charactersMountHealthy = false
  if (structure.hasCharactersSprite) {
    ctx?.throwIfAborted()
    let charSession
    try {
      charSession = await inspectInEditorBrowser(archivePath, 'characters', opts.gl, ctx, true)
      charactersMountHealthy = charSession.mountHealthy
      charactersGraph = {
        sprite: charSession.unpacked.sprite,
        vmBlocks: charSession.mounted.vmBlocks,
        mounted: charSession.mounted.mounted,
        scripts: charSession.mounted.scripts,
        mountedScripts: charSession.mounted.mountedScripts,
        missing: charSession.mounted.missing.length,
        wrongEdges: charSession.mounted.wrongEdges.length,
        wrongFields: charSession.mounted.wrongFields.length,
        unrendered: charSession.mounted.unrendered.length,
        removedOutsidePrototypes: charSession.removedOutsidePrototypes.length,
      }
    } catch (error) {
      ctx?.throwIfAborted()
      result.errors.push('Characters mount: ' + (error instanceof Error ? error.message : String(error)))
    } finally {
      if (charSession) {
        await closeSkSession(charSession.session, ctx)
        result.errors.push(
          ...charSession.session.errors,
          ...charSession.session.unexpected.map(u => 'characters unexpected: ' + u),
        )
      }
    }
  }

  const checks: Record<string, boolean> = {
    ...result.checks,
    archiveStructureValid: structure.passed,
    charactersMountHealthy,
    editedGreenFlag: edited.passed,
    cleanBrowser: result.errors.length === 0,
  }
  const passed = Object.values(checks).every(Boolean)
  return {
    ...result,
    durationMs: Date.now() - started,
    status: passed ? 'passed' : 'failed',
    passed,
    checks,
    evidence: {...result.evidence, structure, charactersGraph, edited},
  }
}
