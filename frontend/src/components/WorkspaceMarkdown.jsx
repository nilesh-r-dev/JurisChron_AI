import Markdown from "react-markdown";
export * from "react-markdown";
import { useMemberWorkspace } from "../hooks/useWorkspaceApi";

// Original Markdown renderer and custom component props are kept unchanged for
// the owner, regardless of the installed ChatMessage markup or formatting.
const privateElements = ["p","div","span","a","strong","b","em","i","del","s","blockquote","ul","ol","li","h1","h2","h3","h4","h5","h6","pre","code","hr","br","table","thead","tbody","tfoot","tr","th","td","sup","sub","input"];
const safeReportUrl=(href)=>typeof href==='string' && /^\/api\/member\/reports\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/download$/.test(href) ? href : '';
const safeReportAnchor=({href,children})=>safeReportUrl(href)?<a href={href} download>{children}</a>:<span>{children}</span>;
const privateAnchor=safeReportAnchor;
const hiddenImage=()=>null;

export default function WorkspaceMarkdown(props) {
  const member=useMemberWorkspace();
  if (!member) return <Markdown {...props}/>;
  // Model output and uploaded evidence can contain untrusted URLs or raw HTML.
  // Prevent them from causing requests or navigating away from the workspace.
  return <Markdown {...props}
    skipHtml={true}
    allowedElements={privateElements}
    allowElement={undefined}
    disallowedElements={undefined}
    unwrapDisallowed={false}
    rehypePlugins={[]}
    urlTransform={safeReportUrl}
    components={{...props.components,a:privateAnchor,img:hiddenImage}}
  />;
}
