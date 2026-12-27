// Display only: keep the full locator and source URL in the original data.
export function isPublicLegalSource(source) {
  return ['public_law','public_judgment'].includes(source?.source_kind)
}

export function stripPublicPdfLocator(reference) {
  return String(reference ?? '').replace(/(?:\s*[·—–,:-]\s*)?\bPDF\s+page\s+\d+\s*$/i,'').trim()
}

export function visibleSourceReference(source) {
  const ref=source?.source_reference || (source?.page_number ? 'PDF page '+source.page_number : '')
  return isPublicLegalSource(source) ? stripPublicPdfLocator(ref) : ref
}

function mdEscape(value) {
  return String(value ?? '').replace(/[\\`*_\[\]<>]/g,'\\$&')
}

export function cleanPublicAnswer(answer,sources=[]) {
  if(typeof answer!=='string')return answer
  // Recognize only the exact generated public citation headers, never the
  // contents of quoted passages or the private case references.
  for(const source of sources) {
    if(!isPublicLegalSource(source))continue
    const ref=source.source_reference || ''
    const short=stripPublicPdfLocator(ref)
    if(ref===short)continue
    const title=mdEscape(source.filename)
    const oldHeader='- **'+title+' — '+mdEscape(ref)+':**'
    const newHeader='- **'+title+(short?' — '+mdEscape(short):'')+':**'
    answer=answer.split(oldHeader).join(newHeader)
  }
  // Exact legacy system messages/headings, not arbitrary text in documents.
  if(answer.startsWith('No reliable matching passage was found in the approved public library.'))
    answer=answer.replace('No reliable matching passage was found in the approved public library.','No reliable matching legal source was found.')
  return answer.replace(/^(#{1,6} |\*\*)General information \(not verified against the library\)(\*\*)?$/gm,
    (_,prefix,suffix='')=>prefix+'General information (not source-verified)'+suffix)
}
