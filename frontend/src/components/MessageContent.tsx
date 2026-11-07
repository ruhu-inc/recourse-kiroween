import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

function safeLink(url: string): string | undefined {
  if (url.startsWith("#")) return url;
  try {
    const parsed = new URL(url);
    if (["https:", "http:"].includes(parsed.protocol) && !parsed.username && !parsed.password) {
      return url;
    }
  } catch {
    // Generated links must identify a web source or an in-page reference.
  }
  return undefined;
}

export function MessageContent({ text }: { text: string }) {
  return <div className="message-content">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={["img"]}
      urlTransform={safeLink}
      components={{
        a: ({ href, children }) => href
          ? <a href={href} target={href.startsWith("#") ? undefined : "_blank"}
            rel={href.startsWith("#") ? undefined : "noopener noreferrer"}>{children}</a>
          : <>{children}</>,
        table: ({ children }) => <div className="message-table"><table>{children}</table></div>,
      }}>
      {text}
    </Markdown>
  </div>;
}
