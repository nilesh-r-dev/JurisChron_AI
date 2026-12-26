export function AiPrivacyText({provider,privateAllowed=false}) {
  if(provider==="ollama")return <p className="ai-privacy-text">AI requests are processed on the service operator’s computer. Search sources avoids that processing.</p>;
  if(provider!=="groq")return <p className="ai-privacy-text">Search sources uses your workspace records. AI processing details are available when the AI connection is ready.</p>;
  return <p className="ai-privacy-text">General AI questions and approved public legal excerpts are processed by Groq. {privateAllowed?"Case excerpts and recent conversation are sent only if you enable the option below.":"Private case excerpts and past conversation remain in your workspace; use Search sources for case research."} Only submit material you are authorized to share. Review important legal information against the original sources.</p>;
}
