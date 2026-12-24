# Hosting MSIS3 HFR Edition

The export is a staging directory. Nothing here creates a service, uploads game data or assigns a domain. See PLAYER.md for the controls and local imports.

Run `node play.ts` in this directory with Node 24 or newer for a loopback-only play session. It serves the files listed in the receipt under `public/` and the campaign archive. The Worker is only needed to exercise the R2 binding or deploy the site.

## Before release

Review the supplied game media, soundtrack, voice lines, credits and runtime notices before public redistribution. Keep imported player files out of the deployment. A private bucket protects direct storage access. **The Worker serves game downloads to anyone who can reach its route.** For a private trial, restrict the entire hostname and change the archive cache policy to private before granting access.

Use a dedicated HTTPS origin. The player uses the TurboWarp compiler, which requires dynamic code generation. Serve only the exported web files and the matching archive. Never expose the development recorder, credentials, the source checkout or a file upload endpoint on this origin.

## Staging layout

- `public/` contains the player, menus, artwork, credits and pinned extensions. This is the only static asset root.
- `archives/` contains the campaign. Its size exceeds the [Workers Static Assets file limit](https://developers.cloudflare.com/workers/platform/limits/). Store this file in a dedicated private R2 bucket using the exact key shown by `receipt.json`.
- `worker.ts` streams the matching R2 object for GET or HEAD at `/archives/<64 lowercase hex digits>.sb3`. It handles validators, single byte ranges and invalid ranges. Multiple ranges fall back to the full file. Other requests go to the static asset binding.
- `wrangler.jsonc` binds the private bucket as GAME and the shell as ASSETS. Replace the bucket placeholder in a deployment copy. Keep preview URLs and direct public R2 access disabled. Add the intended custom domain only when ready.

## Rehearsal and release

1. Check the SHA-256 and byte counts in the receipt against the staged files. Preserve the archive name. A new build gets a new URL.
2. To rehearse with Wrangler locally, fill in the bucket name, seed local R2 with the staged archive and run the Worker from the staged directory. Keep the rehearsal local.
3. For an approved release, store the archive first, then deploy the Worker and shell together. Revalidate the HTML entry page on each visit. The Worker sets one year of immutable browser caching on public archive responses. It streams from R2 and makes no guarantee of edge cache hits.
4. Verify the public URL and credits in a fresh browser. Check full download, HEAD, a single range, the checksum, loading, audio unlock, act entry, pause and resume. Retain the prior archive while old pages can still reference it. Roll back the shell and Worker together if needed.

See Cloudflare's [R2 Workers API](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/) and [asset routing](https://developers.cloudflare.com/workers/static-assets/routing/) for the binding contracts.
