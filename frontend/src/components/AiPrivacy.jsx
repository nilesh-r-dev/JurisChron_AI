export function AiPrivacyText() {
  return <p className="ai-privacy-text">Using Ask AI sends your question, relevant case excerpts and recent conversation to the service operator’s computer for processing. Search sources does not send this information to that computer. Only submit material you are authorized to share.</p>;
}

export default function AiPrivacy() {
  return <details className="ai-privacy-control">
    <summary>AI privacy</summary>
    <AiPrivacyText />
  </details>;
}
