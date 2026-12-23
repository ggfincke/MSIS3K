// web/compile-names.ts
// let every compiled script share one set of costume & sound names

/**
 * Give the compiler the set it would otherwise rebuild for every script.
 *
 * The compiler's constructor fills namesOfCostumesAndSounds from runtime.targets, then assigns oldCompilerStub.
 * Setters on its prototype hand over the finished set at the first & hide the targets until the second.
 */
export function shareCompileNames(vm:any):boolean {
  const Generator=vm.exports.these_broke_before_and_will_break_again().ScriptTreeGenerator, {prototype}=Generator
  const {runtime}=vm, target=runtime.getTargetForStage()
  const build=()=>new Generator({target,blockContainer:target.blocks})
  delete prototype.namesOfCostumesAndSounds
  delete prototype.oldCompilerStub
  const stock=build(), names=stock.namesOfCostumesAndSounds
  const hidden=Object.create(runtime,{targets:{value:[]}})
  const settle=(owner:any,key:string,value:unknown)=>
    Object.defineProperty(owner,key,{value,writable:true,enumerable:true,configurable:true})
  Object.defineProperty(prototype,'namesOfCostumesAndSounds',{configurable:true,set() {
    settle(this,'namesOfCostumesAndSounds',names)
    this.runtime=hidden
  }})
  Object.defineProperty(prototype,'oldCompilerStub',{configurable:true,set(value) {
    settle(this,'oldCompilerStub',value)
    this.runtime=runtime
  }})
  const shared=build()
  const same=names instanceof Set&&shared.namesOfCostumesAndSounds===names&&shared.runtime===stock.runtime&&
    shared.oldCompilerStub===stock.oldCompilerStub&&Object.keys(shared).join()===Object.keys(stock).join()
  if(!same) {
    delete prototype.namesOfCostumesAndSounds
    delete prototype.oldCompilerStub
    console.warn('The script compiler changed, so every script lists the costume names again.')
  }
  return same
}
