import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { safeLink } from "../lib/sources";

// `citations` lists the answer's sources in order (their URLs). A link to one
// of them is followed by a small numbered marker that matches the numbered list
// under the answer; pressing it calls `onCite` with the source's position.
export function MessageContent({ text, citations, onCite }: {
  text: string;
  citations?: readonly string[];
  onCite?: (index: number) => void;
}) {
  return <div className="message-content">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={["img"]}
      urlTransform={safeLink}
      components={{
        a: ({ href, children }) => {
          if (!href) return <>{children}</>;
          const link = <a href={href} target={href.startsWith("#") ? undefined : "_blank"}
            rel={href.startsWith("#") ? undefined : "noopener noreferrer"}>{children}</a>;
          const index = citations ? citations.indexOf(href) : -1;
          if (index < 0 || !onCite) return link;
          return <>{link}<button type="button" className="cite-marker"
            aria-label={`Source ${index + 1}`} title={`Source ${index + 1}`}
            onClick={() => onCite(index)}>{index + 1}</button></>;
        },
        table: ({ children }) => <div className="message-table"><table>{children}</table></div>,
      }}>
      {text}
    </Markdown>
  </div>;
}
