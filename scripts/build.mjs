// Production build: hashed file names, code splitting, fonts as files. dist/ is rebuilt from scratch.
import esbuild from 'esbuild';
import fs from 'node:fs/promises';
import path from 'node:path';

const analyze = process.argv.includes('--analyze');
await fs.rm('dist', { recursive: true, force: true });
await fs.mkdir('dist/assets/fonts', { recursive: true });

const result = await esbuild.build({
  entryPoints: { app: 'src/main.jsx' },
  bundle: true,
  splitting: true,
  format: 'esm',
  outdir: 'dist/assets',
  entryNames: '[name]-[hash]',
  chunkNames: 'chunk-[hash]',
  assetNames: '[name]-[hash]',
  minify: true,
  target: ['chrome110', 'edge110', 'firefox115', 'safari16'],
  external: ['/assets/*'],
  jsx: 'automatic',
  define: { 'process.env.NODE_ENV': '"production"' },
  legalComments: 'none',
  metafile: true,
});

const fonts = [
  ['@fontsource-variable/schibsted-grotesk/files', ['schibsted-grotesk-latin-wght-normal.woff2', 'schibsted-grotesk-latin-ext-wght-normal.woff2']],
  ['@fontsource-variable/newsreader/files', ['newsreader-latin-wght-normal.woff2', 'newsreader-latin-ext-wght-normal.woff2', 'newsreader-latin-wght-italic.woff2']],
  ['@fontsource/ibm-plex-mono/files', ['ibm-plex-mono-latin-400-normal.woff2', 'ibm-plex-mono-latin-ext-400-normal.woff2', 'ibm-plex-mono-latin-500-normal.woff2', 'ibm-plex-mono-latin-ext-500-normal.woff2']],
];
for (const [dir, files] of fonts) {
  for (const file of files) await fs.copyFile(path.join('node_modules', dir, file), path.join('dist/assets/fonts', file));
}

const outputs = Object.keys(result.metafile.outputs);
const js = path.basename(outputs.find((f) => /app-.*\.js$/.test(f)));
const css = path.basename(outputs.find((f) => /app-.*\.css$/.test(f)));
const html = `<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#f3f4f1" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#111215" media="(prefers-color-scheme: dark)">
<title>GabiOS</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect x='3' y='3' width='26' height='26' rx='4' fill='none' stroke='%235a3fd9' stroke-width='3'/%3E%3Ctext x='16' y='22' text-anchor='middle' font-family='Arial' font-weight='800' font-size='15' fill='%235a3fd9'%3EG%3C/text%3E%3C/svg%3E">
<link rel="preload" href="/assets/fonts/schibsted-grotesk-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/schibsted-grotesk-latin-ext-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/${css}">
<script>try{var p=JSON.parse(localStorage.getItem('gabios.prefs')||'{}');if(p.theme&&p.theme!=='system')document.documentElement.setAttribute('data-theme',p.theme);if(p.density)document.documentElement.setAttribute('data-density',p.density)}catch(e){}</script>
</head>
<body>
<div id="root"></div>
<noscript>GabiOS arayüzü için JavaScript gerekli.</noscript>
<script type="module" src="/assets/${js}"></script>
</body>
</html>
`;
await fs.writeFile('dist/index.html', html);

let total = 0;
for (const [file, info] of Object.entries(result.metafile.outputs)) {
  total += info.bytes;
  console.log(`${(info.bytes / 1024).toFixed(1).padStart(8)} KB  ${file}`);
}
console.log(`${(total / 1024).toFixed(1).padStart(8)} KB  toplam (fontlar hariç)`);
if (analyze) await fs.writeFile('dist/meta.json', JSON.stringify(result.metafile));
