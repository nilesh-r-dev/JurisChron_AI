import { t, useLanguage } from "./i18n/language.jsx";
import { useTheme } from "./hooks/useTheme";
import { ChatProvider } from "./context/ChatContext";
import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState
} from "react";

import {
  Routes,
  Route,
  Navigate,
  useNavigate,
  useLocation
} from "react-router-dom";

import { useWorkspaceApi, useMemberWorkspace } from "./hooks/useWorkspaceApi";
import { useWorkspaceAccount } from "./components/AuthGate";
import MainLayout from "./layouts/MainLayout";

const LearningStudio = lazy(() => import("./pages/LearningStudio"));
const Chat = lazy(() => import("./pages/Chat"));
const Cases = lazy(() => import("./pages/Cases"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Documents = lazy(() => import("./pages/Documents"));
const Timeline = lazy(() => import("./pages/Timeline"));
const LegalResearch = lazy(() => import("./pages/LegalResearch"));
const Analytics = lazy(() => import("./pages/Analytics"));
const Settings = lazy(() => import("./pages/Settings"));

export default function App() {
  useLanguage();
  const api=useWorkspaceApi(), member=useMemberWorkspace();
  const account=useWorkspaceAccount(), cloud=!!account?.cloud;
  const storageKey=cloud?"jurischron.cloud.active."+account.id:"jurischron.active.session";
  const [workerOnline,setWorkerOnline]=useState(null);
  const [aiProvider,setAiProvider]=useState(null);
  const [privateAiAllowed,setPrivateAiAllowed]=useState(false);
  const privateAiKey=cloud?"jurischron.groq.private-ai.v1."+account.id:"";
  const [privateAiConsent,setPrivateAiConsent]=useState(()=>{
    try{return Boolean(privateAiKey&&localStorage.getItem(privateAiKey)==="1")}catch{return false}
  });
  function changePrivateAiConsent(enabled){
    const allowed=enabled===true&&privateAiAllowed&&aiProvider==="groq";
    setPrivateAiConsent(allowed);
    try{if(privateAiKey){if(allowed)localStorage.setItem(privateAiKey,"1");else localStorage.removeItem(privateAiKey)}}catch{}
  }

  const [sessions, setSessions] = useState([]);
  const [totalChats, setTotalChats] = useState(0);
  const [cases, setCases] = useState([]);
  const [active, setActive] = useState(null);
  const [caseId, setCaseId] = useState("");
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [voiceContextRevision, setVoiceContextRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const [online, setOnline] = useState(null);
  const [menuOpen, setMenuOpen] = useState(false);

  const { theme, dark, setTheme, toggleTheme } = useTheme();

  const lock = useRef(false);
  const interruptedTurn = useRef(null);
  const navigate = useNavigate();
  const location = useLocation();

  

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  async function refresh() {

    // Apply each response as soon as it arrives rather than holding the case
    // list and chat history until the slowest startup endpoint has finished.
    const jobs = [
      api("/chat/health").then(health => {
        if(cloud){
          setWorkerOnline(!!health?.worker_online);
          setAiProvider(health?.ai_provider||"ollama");
          setPrivateAiAllowed(health?.private_ai_allowed===true);
        }
        setOnline(health?.status==="ok");
      }, error => {
        if(cloud)setPrivateAiAllowed(false);
        setOnline(false);
        throw error;
      }),
      api("/chat/sessions?limit=200").then(history => {
        const list = history.sessions || [];
        setSessions(list);
        setTotalChats(history.total ?? list.length);
        setActive(old => old ? list.find(s => s.session_id === old.session_id) || old : null);
      }),
      api("/cases").then(library => setCases(library.cases || []))
    ];
    const results=await Promise.allSettled(jobs);
    const failed=results.filter(item=>item.status==="rejected");
    if(failed.length)setError(failed.map(item=>item.reason.message).join(" | "));
  }

  
  function rememberChat(sessionId) {
    try {
      if (sessionId) {
        localStorage.setItem(
          storageKey,
          sessionId
        );
      } else {
        localStorage.removeItem(
          storageKey
        );
      }
    } catch (error) {
      console.warn(error);
    }
  }

  useEffect(() => {
    refresh();
    try {
      const saved = localStorage.getItem(
        storageKey
      );
      if (saved && location.pathname === "/") openChat(saved);
    } catch (error) {
      console.warn(error);
    }
  }, []);


  async function run(action) {

    if (lock.current) return;

    lock.current = true;
    setBusy(true);
    setError("");

    try {
      await action();
    } catch (error) {
      setError(error.message || "Request failed.");
    } finally {
      lock.current = false;
      setBusy(false);
      setPending("");
    }
  }

  function newChat(id = "") {
    interruptedTurn.current = null;
    setVoiceContextRevision(v => v + 1);

    setActive(null);
    rememberChat(null);
    setCaseId(id);
    setMessages([]);
    setQuestion("");
    setError("");
    setMenuOpen(false);

    navigate("/");
  }

  function changeCaseContext(id) {
    if (lock.current || waiting || id === caseId) return;
    // Never reassign an existing conversation to another case. Selecting a
    // different context starts a fresh draft and keeps the old chat intact.
    if (active) {
      newChat(id);
    } else {
      setVoiceContextRevision(v => v + 1);
      setCaseId(id);
    }
  }

  function openChat(id) {

    run(async () => {

      const session = await api(
        "/chat/sessions/" + encodeURIComponent(id)
      );

      setActive(session);
      rememberChat(session.session_id);
      setCaseId(session.case_id || "");
      setMessages(session.messages || []);
      setQuestion("");
      setMenuOpen(false);

      navigate("/");
    });
  }

  const waiting = cloud && messages.some(m=>["queued","running"].includes(m.response?.status));
  useEffect(()=>{
    if(!waiting||!active?.session_id)return;
    let stopped=false,timer,failures=0,notice="";
    const tick=async()=>{
      try{
        const d=await api("/chat/sessions/"+encodeURIComponent(active.session_id));
        if(!stopped){setMessages(d.messages||[]);if(notice)setError(old=>old===notice?"":old);failures=0;notice=""}
      }
      catch(e){
        if(stopped)return;
        if([401,403,404].includes(e.status)){setError(e.message);return}
        if(++failures>=2){notice="Your answer is saved or still being prepared. Reconnecting…";setError(notice)}
      }
      if(!stopped)timer=setTimeout(tick,failures?8000:4000);
    };
    timer=setTimeout(tick,1500);
    return()=>{stopped=true;clearTimeout(timer)};
  },[waiting,active?.session_id,api]);
  function send(text, askAI = false) {

    const q = String(text || "").trim();

    if (!q || waiting) return;
    if(lock.current)return;
    const isReport=cloud && /\b(?:generate|make|create|download|export)\b.*\b(?:pdf|report)\b/i.test(q);
    const useOllama=cloud&&!isReport&&askAI===true;

    run(async () => {

      setPending("Thinking…");
      if(isReport){
        if(!caseId)throw Error("Select a case before generating a PDF report.");
        await api("/cloud-report/"+encodeURIComponent(caseId),"GET",{mode:/\b(?:full evidence|evidence appendix|with evidence)\b/i.test(q)?"evidence":"brief"});
        setQuestion("");
        return;
      }

      let session = active;

      if (!session) {
        session = await api(
          "/chat/sessions",
          "POST",
          caseId ? { case_id: caseId } : {}
        );

        setActive(session);
      rememberChat(session.session_id);
      }

      // Keep the same ID when manually retrying an interrupted submission
      // in the same conversation. The backend never inserts a second turn.
      let requestId;
      if(cloud){
        const previous=interruptedTurn.current;
        requestId=previous?.sessionId===session.session_id&&previous?.question===q&&previous?.askAI===useOllama?previous.id:crypto.randomUUID();
        interruptedTurn.current={sessionId:session.session_id,question:q,askAI:useOllama,id:requestId};
      }
      const answer = await api(
        "/chat/memory",
        "POST",
        {
          session_id: session.session_id,
          question: q,
          ...(cloud?{request_id:requestId,use_ollama:useOllama,...(useOllama&&aiProvider==="groq"&&privateAiAllowed&&privateAiConsent?{allow_private_ai:true}:{})}:{})
        }
      );

      interruptedTurn.current=null;
      setMessages(old => [
        ...old.filter(m=>!answer.id || m.response?.id!==answer.id),
        {
          question: q,
          answer: answer.answer,
          response: answer
        }
      ]);

      setQuestion("");

      // A secondary history/health refresh must not block a completed answer
      // or replace it with an unrelated error.
      api("/chat/sessions?limit=200").then(history=>{
        const list=history.sessions||[];
        setSessions(list);
        setTotalChats(history.total??list.length);
        setActive(old=>old?list.find(s=>s.session_id===old.session_id)||old:null);
      }).catch(()=>{});
    });
  }

  function upload(files) {

    if (!files.length) return;

    run(async () => {

      setPending(
        "Uploading and indexing " +
        files.length +
        " document(s)..."
      );

      const form = new FormData();

      for (const file of files) {
        form.append("files", file);
      }

      const result = await api(
        "/upload-multiple",
        "POST",
        form
      );

      if (!result.case_id) {
        throw new Error(
          "Upload did not return a case ID."
        );
      }

      newChat(result.case_id);

      await refresh();
      if(result.upload_warnings?.length||result.index_warnings?.length)setError([result.upload_warnings?.length?`${result.uploaded_count} of ${files.length} files uploaded. ${result.upload_warnings.join("; ")}`:"",result.index_warnings?.length?"Indexing needs review: "+result.index_warnings.join("; "):""].filter(Boolean).join(" "));
    });
  }

  function rename() {

    if (!active || busy) return;

    const title = window.prompt(
      t("New conversation title"),
      active.title || ""
    );

    if (!title?.trim()) return;

    run(async () => {

      const updated = await api(
        "/chat/sessions/" +
        encodeURIComponent(active.session_id),
        "PATCH",
        { title: title.trim() }
      );

      setActive(updated);

      await refresh();
    });
  }

  function remove() {

    if (!active || busy) return;

    if (!window.confirm(
      t("Delete this conversation? Case documents are stored separately.")
    )) return;

    run(async () => {

      await api(
        "/chat/sessions/" +
        encodeURIComponent(active.session_id),
        "DELETE"
      );

      newChat();

      await refresh();
    });
  }

  const routeTitle = ({
  "/cases": "Case Library",
  "/dashboard": "Dashboard",
  "/documents": "Documents",
  "/timeline": "Timeline",
  "/legal-research": "Legal Research",
  "/analytics": "Analytics",
  "/settings": "Settings",
  "/learning-studio": "Learning Studio"
})[location.pathname];
  const pageTitle=routeTitle?t(routeTitle):active?.title&&active.title!=="New conversation"?active.title:t("New conversation");

  const ui = {
    cloud,learningOwner:account?.learningOwner,workerOnline,waiting,aiProvider,privateAiAllowed,privateAiConsent,changePrivateAiConsent,
    voiceContextRevision,
    sessions,
    totalChats,
    cases,
    active,
    caseId,
    setCaseId: changeCaseContext,
    messages,
    question,
    setQuestion,
    busy,
    pending,
    error,
    online,
    menuOpen,
    setMenuOpen,
    dark,
    pageTitle,

    chatPage: location.pathname === "/",

    theme, setTheme, toggleTheme,

    clearError: () => setError(""),

    refresh: () => run(refresh),

    newChat,
    openChat,
    send,
    upload,
    rename,
    remove
  };

  return (
    <ChatProvider value={ui}>
<MainLayout ui={ui}>

      <Suspense fallback={<p className="page">{t("Loading workspace...")}</p>}>

        <Routes>
        <Route path="/learning-studio" element={cloud && account?.learningOwner===true?<LearningStudio cloudApi={api}/>:cloud && account?.learningOwner===null?<section className="page"><p role="status">{t("Checking access…")}</p></section>:member?<section className="page"><h1>{t("Learning Studio")}</h1><p>{t("Learning Studio is reserved for the owner. Your private chats and documents remain available in your own workspace.")}</p></section>:<LearningStudio/>} />

          <Route
            path="/"
            element={<Chat ui={ui} />}
          />

          <Route
            path="/cases"
            element={<Cases ui={ui} />}
          />

          <Route
            path="/dashboard"
            element={<Dashboard ui={ui} />}
          />

          <Route
            path="*"
            element={<Navigate to="/" replace />}
          />

        <Route path="/documents" element={<Documents ui={ui} />} />
<Route path="/timeline" element={<Timeline ui={ui} />} />
<Route path="/legal-research" element={<LegalResearch ui={ui} />} />
<Route path="/analytics" element={<Analytics ui={ui} />} />
<Route path="/settings" element={<Settings ui={ui} />} />
</Routes>

      </Suspense>

    </MainLayout>
</ChatProvider>
  );
}

