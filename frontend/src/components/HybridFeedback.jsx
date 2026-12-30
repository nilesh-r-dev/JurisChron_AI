import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import {useEffect,useRef,useState} from "react";
import {ThumbsUp,ThumbsDown,X} from "lucide-react";
import {useWorkspaceApi,useMemberWorkspace} from "../hooks/useWorkspaceApi";
import {useChat} from "../hooks/useChat";
import "./HybridFeedback.css";

const REASONS=["Incorrect information","Did not answer my question","Missing or wrong sources","Too much or too little detail","Language or wording problem","Other"];
export default function HybridFeedback({message}){
  useLanguage();
  const member=useMemberWorkspace(),api=useWorkspaceApi(),ui=useChat();
  const data=message.response||message, sessionId=ui.active?.session_id||ui.active?.id;
  const index=ui.messages.indexOf(message),turnId=data.member_turn_id;
  const key=member?turnId:sessionId+":"+index+":"+message.question;
  const [rating,setRating]=useState(null),[open,setOpen]=useState(false),[busy,setBusy]=useState(false),[reason,setReason]=useState(""),[comment,setComment]=useState(""),[correction,setCorrection]=useState(""),[notice,setNotice]=useState(""),[error,setError]=useState("");
  const ownerTarget=useRef(null),revision=useRef(0);
  const available=member?!!turnId:!!sessionId&&index>=0;
  const route="/chat/hybrid-feedback/"+encodeURIComponent(sessionId||"")+"/"+index;
  function matches(target){return target.question===message.question&&target.answer===(data.answer??message.answer??"");}
  useEffect(()=>{
    const rev=++revision.current;
    setRating(member?data.rating||null:null);setOpen(false);setBusy(false);setReason("");setComment("");setCorrection("");setNotice("");setError("");ownerTarget.current=null;
    if(!member&&available){
      api(route).then(t=>{if(revision.current===rev&&matches(t)){ownerTarget.current=t;setRating(t.rating||null);}}).catch(()=>{});
    }
    return ()=>{revision.current++;};
  },[key,member,available]);
  if(!available)return null;
  async function save(value){
    if(busy)return;
    const rev=revision.current;
    setBusy(true);setError("");setNotice("");
    try{
      const note=value==="down"?[reason&&"Reason: "+reason,comment.trim()&&"Improve: "+comment.trim()].filter(Boolean).join("\n"):"";
      const fix=value==="down"?correction.trim():"";
      if(member){
        const combined=[note,fix&&"Suggested correction: "+fix].filter(Boolean).join("\n");
        await api("/turns/"+encodeURIComponent(turnId)+"/feedback","POST",{rating:value,comment:combined.slice(0,1000)});
      }else{
        const target=ownerTarget.current||await api(route);
        if(!matches(target))throw Error("The saved answer changed. Reopen the conversation before rating.");
        await api("/chat/hybrid-feedback","POST",{session_id:sessionId,index,turn_id:target.turn_id,fingerprint:target.fingerprint,rating:value,comment:note,correction:fix});
      }
      if(revision.current!==rev)return;
      setRating(value);setOpen(false);setNotice(value==="down"?"Feedback saved. It will not be published or used for automatic training.":"Thanks for your feedback.");
    }catch(e){if(revision.current===rev)setError(e.message||"Could not save feedback. Please retry.");}
    finally{if(revision.current===rev)setBusy(false);}
  }
  return <div className="jc-hybrid-feedback">
    <div className="jc-feedback-actions">
      <button className="icon" type="button" aria-label={t("Helpful answer")} title={t("Helpful answer")} aria-pressed={rating==="up"} disabled={busy} onClick={()=>save("up")}><ThumbsUp size={17}/></button>
      <button className="icon" type="button" aria-label={t("Unhelpful answer")} title={t("Tell us how to improve")} aria-pressed={rating==="down"} disabled={busy} onClick={()=>{setOpen(true);setNotice("");setError("");}}><ThumbsDown size={17}/></button>
      {notice&&<small role="status">{uiMessage(notice)}</small>}
    </div>
    {open&&<form className="jc-feedback-form" onSubmit={e=>{e.preventDefault();save("down");}}>
      <div className="jc-feedback-head"><strong>{t("What went wrong?")}</strong><button className="icon" type="button" aria-label={t("Close feedback")} disabled={busy} onClick={()=>setOpen(false)}><X size={17}/></button></div>
      <label>{t("Reason")}<select value={reason} onChange={e=>setReason(e.target.value)} required disabled={busy}><option value="">{t("Choose a reason")}</option>{REASONS.map(r=><option key={r} value={r}>{t(r)}</option>)}</select></label>
      <label>{t("How should I improve this answer?")}<textarea value={comment} onChange={e=>setComment(e.target.value)} maxLength={400} rows={3} placeholder={t("Tell us what was missing or incorrect…")} disabled={busy}/></label>
      <label>{t("Suggested correct answer (optional)")}<textarea value={correction} onChange={e=>setCorrection(e.target.value)} maxLength={400} rows={2} placeholder={t("Provide a correction if you know it")} disabled={busy}/></label>
      <div className="jc-feedback-actions"><button className="primary" disabled={busy||!reason}>{busy?t("Saving…"):t("Submit feedback")}</button><button className="outline" type="button" disabled={busy} onClick={()=>setOpen(false)}>{t("Cancel")}</button></div>
    </form>}
    {error&&<small className="error" role="alert">{uiMessage(error)}</small>}
  </div>;
}

