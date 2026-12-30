// tools/play/player-page.mjs
// share the native player page between the local server and offline exports

const escapeTitle = title => String(title).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))

export const playerPage = (title, script) => `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeTitle(title)} · MSIS3</title><style>
*{box-sizing:border-box}body{margin:0;height:100dvh;background:#06132f;color:#e7f1fc;font:16px system-ui;display:grid;place-items:center;padding:16px}
#player{width:100%;height:100%;min-height:0;display:grid;grid-template-rows:auto minmax(0,1fr) auto;gap:12px}
#screen{width:100%;min-height:0;background:#020817;box-shadow:0 12px 50px #0008;overflow:hidden}
#app{width:100%;height:100%}canvas{image-rendering:crisp-edges;image-rendering:pixelated}nav{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
button{font:inherit;border:1px solid #5479a0;background:#144777;color:#fff;padding:8px 14px;cursor:pointer}select{font:inherit;border:1px solid #5479a0;background:#0b2a4c;color:#fff;padding:7px 8px;max-width:100%}button:disabled{opacity:.5;cursor:wait}button:focus-visible,select:focus-visible{outline:2px solid #f4d53b;outline-offset:3px}small{color:#a4d4f6}
#player:fullscreen,#player:-webkit-full-screen{width:100vw;height:100dvh;padding:12px;background:#06132f}#player:fullscreen #screen,#player:-webkit-full-screen #screen{aspect-ratio:auto}#player:fullscreen nav,#player:-webkit-full-screen nav{flex-wrap:nowrap}
@media(max-width:560px){body{padding:8px}#player{gap:8px}nav{gap:6px}button{padding:7px 9px;font-size:14px}small{font-size:12px}}
</style><main id="player"><nav aria-label="Player controls"><label for="archive">Archive</label><select id="archive"></select><button id="start" disabled>Start game</button><button id="stop">Stop</button><button id="fullscreen" disabled>Fullscreen</button><small id="status" role="status">Loading…</small></nav><div id="screen"><div id="app" aria-label="Modern Sonic in Sonic 3 &amp; Knuckles game"></div></div><small><span id="keys">Arrows move · Z jump/homing · X boost · Down roll/stomp · Down + Z spin dash · Enter pause · M music</span><br>Gamepad (TurboWarp archives): D-pad/stick move · A/B jump · X/Y/RT boost · Down + A spin dash · Start pause</small></main>${script}</html>`
