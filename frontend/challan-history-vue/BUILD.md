# Challan history page (Vue) - build

Bundle served at `static/vue/challan-history/` by
`templates/jobwork_challan_history.html`. Table component:
`frontend/shared/NMTGStandardTable.vue` (imported, not copied).
Data: `GET /ppc/job-work/history/data` (read only).

**Always rebuild from this source. Never hand-patch the built bundle.**

## Rebuild (PowerShell, on the server)

`node_modules` must stay out of the project. Build in a scratch folder.

```powershell
$proj  = "C:\Users\Admin\Desktop\Het\demo2"
$build = "C:\Users\Admin\Desktop\Het\_jmsbuild"
$out   = "$build\out\challan-history"

# 1. fresh copy of this source and the shared component
Remove-Item -Recurse -Force $build -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$build\frontend" | Out-Null
Copy-Item -Recurse "$proj\frontend\challan-history-vue" "$build\frontend\challan-history-vue"
Copy-Item -Recurse "$proj\frontend\shared" "$build\frontend\shared"

# 2. install and build with an explicit output folder outside the project
Set-Location "$build\frontend\challan-history-vue"
npm install --no-audit --no-fund
npx vite build --outDir $out --emptyOutDir

# 3. back up the live bundle, then copy ONLY the built files in
$ts = Get-Date -Format yyyyMMdd_HHmmss
if (Test-Path "$proj\static\vue\challan-history") {
    Copy-Item -Recurse "$proj\static\vue\challan-history" "$build\challan-history.live.bak_$ts"
}
New-Item -ItemType Directory -Force "$proj\static\vue\challan-history" | Out-Null
Copy-Item -Recurse -Force "$out\*" "$proj\static\vue\challan-history\"
```

No Flask restart is needed for a bundle-only change. Ctrl+F5 in the browser.

Dependency versions are pinned in `package.json` to the ones Data View
builds with (vue 3.5.41, primevue 4.5.5, @primeuix/themes 1.2.5,
primeicons 7.0.0, vite 6.4.3, @vitejs/plugin-vue 5.2.4).
