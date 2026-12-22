import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import '../src/components/AuthGate.css'
import '../src/index.css'

try{if(localStorage.getItem("jc-theme")===null)localStorage.setItem("jc-theme",JSON.stringify("black"))}catch{}

createRoot(document.getElementById('root')).render(<App />)
