import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import {visibleSourceReference} from "../services/sourcePresentation.js";
import {useWorkspaceApi} from "../hooks/useWorkspaceApi";
import {useState} from "react";
import HybridFeedback from "./HybridFeedback";
import ReactMarkdown from "./WorkspaceMarkdown";

import remarkGfm from "remark-gfm";

import { Scale, BookOpen } from "lucide-react";



function safeUrl(url) {

  try {

    const u = new URL(url, window.location.origin);



    if (

      /^\/chat\/reports\/[a-zA-Z0-9-]+\.pdf$/.test(u.pathname)

      && (

        u.origin === window.location.origin

        || ["127.0.0.1", "localhost"].includes(u.hostname)

      )

    ) {

      return "/api" + u.pathname;

    }



    return ["http:", "https:"].includes(u.protocol)

      ? u.href

      : "";

  } catch {

    return "";

  }

}



export default function ChatMessage({ message }) {
  useLanguage();

  const data = message.response || message;
  const api=useWorkspaceApi(),[downloadError,setDownloadError]=useState("");
  async function download(source){
    setDownloadError("");
    try{await api("/cloud-download/"+encodeURIComponent(source.document_id),"GET",{filename:source.filename});}
    catch(e){setDownloadError(e.message);}
  }



  const sources = [

    ...(Array.isArray(data.sources) ? data.sources : [])

  ];



  for (const section of data.sections || []) {

    if (Array.isArray(section.data?.sources)) {

      sources.push(...section.data.sources);

    }

  }



  return (

    <article className="chat-turn">



      <div className="user-message">

        {message.question}

      </div>



      <div className="answer">



        <div className="answer-title">

          <Scale size={19} />

          <strong>JurisChron AI</strong>

          {!data.cloud && data.status === "unavailable" && <small>{t("Temporarily unavailable")}</small>}

        </div>



        <div className="markdown">

          <ReactMarkdown

            remarkPlugins={[remarkGfm]}

            urlTransform={safeUrl}

            components={{

              a: ({ node, ...props }) => (

                <a

                  {...props}

                  target="_blank"

                  rel="noreferrer"

                />

              )

            }}

          >

            {["queued","running"].includes(data.status)?t("Generating response…"):data.translated_answer || data.answer || message.answer || t("No answer returned.")}

          </ReactMarkdown>

        </div>



        {sources.length > 0 && (

          <details className="sources">

            <summary>

              <BookOpen size={16} />{t("Sources (")}{sources.length})

            </summary>



            {sources.map((source, index) => (

              <div className="source" key={index}>

                <strong>

                  {source.citation_id || ""}{" "}

                  {source.filename || source.act || source.title}

                </strong>



                {visibleSourceReference(source) && <small>{visibleSourceReference(source)}</small>}



                {source.text && <p>{source.text}</p>}



                {data.cloud&&source.document_id&&<button type="button" className="outline" onClick={()=>download(source)}>{t("Download source")}</button>}
                {((!data.cloud||["public_law","public_judgment"].includes(source.source_kind))&&source.source_url) && (

                  <a

                    href={safeUrl(source.source_url)}

                    target="_blank"

                    rel="noreferrer"

                  >{t("View source")}</a>

                )}

              </div>

            ))}

          </details>

        )}



      </div>

    
      {/* JC_V3_QUALITY_DISPLAY */}

      {data.translation_status === "unavailable_english_retained" &&
        <small>{t("Translation could not be completed safely. Showing the original English answer.")}</small>
      }

      {data.quality?.status &&
        <small>{t("Answer checks:")+" "}{t(data.quality.status.replaceAll("_", " "))}{t(". Not an independent factual verification.")}</small>
      }

      {data.translated_answer && data.answer &&
        <details className="sources">
          <summary>{t("Original English answer")}</summary>
          <div style={{
            whiteSpace: "pre-wrap",
            overflowWrap: "anywhere"
          }}>
            {data.answer}
          </div>
        </details>
      }

    {downloadError&&<small role="alert">{uiMessage(downloadError)}</small>}
    <HybridFeedback message={message}/>
  </article>

  );

}


