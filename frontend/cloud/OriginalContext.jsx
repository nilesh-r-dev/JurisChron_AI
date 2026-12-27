import { createContext,useContext,useMemo,useCallback,useState,useEffect } from 'react'
import { LogOut } from 'lucide-react'
import { BrowserRouter } from 'react-router-dom'
import { ThemeProvider } from '../src/context/ThemeContext'
import OriginalApp from '../src/App'
import { request,currentSession } from './client.js'
import { originalAdapter } from './originalAdapter.js'
const Context=createContext(null)
export function useWorkspaceAccountActions(){const c=useContext(Context);return c?{user:c.user,openProfile:c.onEdit,logout:c.onLogout}:null}
export function useWorkspaceAccount(){return useContext(Context)?.user||null}
export function useWorkspaceApi(){const c=useContext(Context);if(!c)throw Error('Private workspace unavailable');return c.api}
export function useMemberWorkspace(){return true}
export function AccountControl(){
  const c=useContext(Context)
  return <div className="jc-account-wrap"><button type="button" className="jc-account-control" title="Edit account profile" onClick={c.onEdit}><span className="jc-avatar">{(c.user.profile.name||c.user.email).slice(0,1).toUpperCase()}</span><span className="jc-account-email">{c.user.profile.name}</span></button><button type="button" className="jc-account-control" title="Sign out" aria-label="Sign out" onClick={c.onLogout}><LogOut size={17}/></button></div>
}
export default function OriginalWorkspace({client,user,onEdit,onLogout}){
  const raw=useCallback(async(path,opts={})=>request(path,{...opts,session:await currentSession(client,user.id)}),[client,user.id])
  const api=useMemo(()=>originalAdapter(raw),[raw])
  const [learningOwner,setLearningOwner]=useState(null)
  useEffect(()=>{let alive=true;setLearningOwner(null);raw('/api/learning/access').then(r=>{if(alive)setLearningOwner(r.owner===true)}).catch(()=>{if(alive)setLearningOwner(false)});return()=>{alive=false}},[raw,user.email])
  return <ThemeProvider><BrowserRouter><Context.Provider value={{user:{...user,role:'member',cloud:true,learningOwner},api,onEdit,onLogout}}><OriginalApp/></Context.Provider></BrowserRouter></ThemeProvider>
}
