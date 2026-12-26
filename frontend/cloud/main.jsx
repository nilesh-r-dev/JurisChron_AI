import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import '../src/components/AuthGate.css'
import '../src/index.css'

try{if(localStorage.getItem("jc-theme")===null)localStorage.setItem("jc-theme",JSON.stringify("black"))}catch{}

// If a cached index refers to a removed chunk after deployment, one reload
// can fetch the current index. Do not loop endlessly on network failure.
window.addEventListener('vite:preloadError',event=>{
  try{
    const key='jurischron.cloud.chunk-retry'
    const previous=Number(sessionStorage.getItem(key)||0)
    if(Date.now()-previous<60000)return
    sessionStorage.setItem(key,String(Date.now()))
    event.preventDefault()
    location.reload()
  }catch{}
})
createRoot(document.getElementById('root')).render(<App />)
