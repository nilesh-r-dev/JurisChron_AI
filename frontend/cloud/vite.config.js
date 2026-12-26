import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath, URL } from 'node:url'
export default defineConfig({
  root: fileURLToPath(new URL('.', import.meta.url)),
  publicDir: fileURLToPath(new URL('../public', import.meta.url)),
  plugins: [{name:'original-cloud-bindings',enforce:'pre',resolveId(source, importer){
    if(!importer||!importer.includes('/src/'))return null
    if(/(?:^|\/)useWorkspaceApi(?:\.js)?$/.test(source)||/(?:^|\/)AuthGate(?:\.jsx)?$/.test(source))return fileURLToPath(new URL('./OriginalContext.jsx',import.meta.url))
    if(/(?:^|\/)MemberCaseActions(?:\.jsx)?$/.test(source))return fileURLToPath(new URL('./OriginalDocumentTools.jsx',import.meta.url))
    return null
  }},react()],
  build: { outDir: fileURLToPath(new URL('../dist-cloud', import.meta.url)), emptyOutDir: true },
  server: { host: '127.0.0.1', fs: { allow: [fileURLToPath(new URL('..', import.meta.url))] },
    proxy: { '/api': { target: 'https://jurischron-ai-backend.onrender.com', changeOrigin: true, proxyTimeout: 115000, timeout: 115000 } } }
})
