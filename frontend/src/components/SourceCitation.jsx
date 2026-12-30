import { t, useLanguage } from "../i18n/language.jsx";
import {visibleSourceReference} from "../services/sourcePresentation.js";
import { BookOpen } from "lucide-react";

function safeUrl(value) {
  if (!value) return "";

  try {
    const url = new URL(value, window.location.origin);

    return ["http:", "https:"].includes(url.protocol)
      ? url.href
      : "";
  } catch {
    return "";
  }
}

export default function SourceCitation({
  sources = [],
  source = null
}) {
  useLanguage();
  const items = (source ? [source] : sources)
    .filter(Boolean);

  const unique = items.filter((item, index) =>
    items.findIndex(other =>
      JSON.stringify(other) === JSON.stringify(item)
    ) === index
  );

  if (!unique.length) return null;

  return (
    <details className="sources">

      <summary>
        <BookOpen size={16} />{t("Sources (")}{unique.length})
      </summary>

      {unique.map((item, index) => (
        <div className="source" key={index}>

          <strong>
            {item.citation_id
              ? "[" + item.citation_id + "] "
              : ""}

            {item.filename ||
              item.act ||
              item.title ||
              t("Source")}
          </strong>

          {visibleSourceReference(item) && <small>{visibleSourceReference(item)}</small>}

          {item.text && <p>{item.text}</p>}

          {safeUrl(item.source_url) && (
            <a
              href={safeUrl(item.source_url)}
              target="_blank"
              rel="noreferrer"
            >{t("Open original source")}</a>
          )}

        </div>
      ))}

    </details>
  );
}