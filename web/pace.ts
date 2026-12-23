// web/pace.ts
// split long work into short slices so the page keeps answering

export interface Pace {
  due:()=>boolean
  rest:()=>Promise<void>
  // from now on, give one slice this long to each frame that asks
  frame:(budgetMs:number)=>void
  // go back to one slice after another
  hurry:()=>void
}

// a hidden tab draws no frames, so work that waits for one goes on this often
const HIDDEN_MS = 500

// a message, unlike a timer, isn't held back by the browser between slices
export function createPace(sliceMs:number):Pace {
  const channel=new MessageChannel()
  const waiting:(()=>void)[]=[]
  let until=performance.now()+sliceMs, watch=0, asked=false
  const slice=(ms:number)=>channel.port2.postMessage(ms)
  channel.port1.onmessage=({data})=>{
    until=performance.now()+data
    waiting.shift()?.()
  }
  return {
    due:()=>performance.now()>=until,
    rest:()=>new Promise(resolve=>{
      waiting.push(resolve)
      if(!watch) slice(sliceMs)
    }),
    frame(budgetMs) {
      watch||=window.setInterval(()=>{
        if(!asked&&waiting.length) slice(sliceMs)
        asked=false
      },HIDDEN_MS)
      asked=true
      if(waiting.length) slice(budgetMs)
    },
    hurry() {
      if(!watch) return
      clearInterval(watch)
      watch=0
      for(const _ of waiting) slice(sliceMs)
    }
  }
}
