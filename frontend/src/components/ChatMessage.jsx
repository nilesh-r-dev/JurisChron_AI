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

          <strong>Assistant</strong>

          <small>{data.status}</small>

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

            {data.translated_answer || data.answer || message.answer || "No answer returned."}

          </ReactMarkdown>

        </div>



        {data.cloud&&data.status==="draft"&&<small>AI draft. Verify all claims and source excerpts; no independent legal verification.</small>}
        {sources.length > 0 && (

          <details className="sources">

            <summary>

              <BookOpen size={16} />

              Sources ({sources.length})

            </summary>



            {sources.map((source, index) => (

              <div className="source" key={index}>

                <strong>

                  {source.citation_id || ""}{" "}

                  {source.filename || source.act || source.title}

                </strong>



                <small>

                  {source.source_reference ||

                    (source.page_number

                      ? "PDF page " + source.page_number

                      : "")}

                </small>



                {source.text && <p>{source.text}</p>}



                {data.cloud&&source.document_id&&<button type="button" className="outline" onClick={()=>download(source)}>Download source</button>}
                {((!data.cloud||["public_law","public_judgment"].includes(source.source_kind))&&source.source_url) && (

                  <a

                    href={safeUrl(source.source_url)}

                    target="_blank"

                    rel="noreferrer"

                  >

                    View source

                  </a>

                )}

              </div>

            ))}

          </details>

        )}



      </div>

    
      {/* JC_V3_QUALITY_DISPLAY */}

      {data.translation_status === "unavailable_english_retained" &&
        <small>
          Translation could not be completed safely.
          Showing the original English answer.
        </small>
      }

      {data.quality?.status &&
        <small>
          Answer checks: {data.quality.status.replaceAll("_", " ")}.
          Not an independent factual verification.
        </small>
      }

      {data.translated_answer && data.answer &&
        <details className="sources">
          <summary>Original English answer</summary>
          <div style={{
            whiteSpace: "pre-wrap",
            overflowWrap: "anywhere"
          }}>
            {data.answer}
          </div>
        </details>
      }

    {downloadError&&<small role="alert">{downloadError}</small>}
    <HybridFeedback message={message}/>
  </article>

  );

}


