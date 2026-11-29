import ReactMarkdown from "react-markdown";
import { Waves } from "lucide-react";
import CodeBlock from "./CodeBlock";

export default function ChatMessage({ message }) {
  const assistant = message.role === "assistant";
  return (
    <article
      className={`chat-message ${message.role}`}
      aria-label={assistant ? "Assistant message" : "Your message"}
    >
      <div className={`message-avatar ${assistant ? "ai-avatar" : ""}`}>
        {assistant ? <Waves size={18} /> : "Y"}
      </div>
      <div className="message-body">
        <strong className="message-author">
          {assistant ? "DeepSeek" : "You"}
        </strong>
        {message.reasoning && (
          <details className="reasoning">
            <summary>Reasoning</summary>
            <p>{message.reasoning}</p>
          </details>
        )}
        {message.content ? (
          <ReactMarkdown
            skipHtml
            components={{
              pre: ({ children }) => <div>{children}</div>,
              code: ({ className, children, ...props }) =>
                /language-/.test(className || "") ||
                String(children).includes("\n") ? (
                  <CodeBlock
                    code={String(children).replace(/\n$/, "")}
                    language={className?.replace("language-", "") || "text"}
                  />
                ) : (
                  <code className="inline-code" {...props}>
                    {children}
                  </code>
                ),
              a: ({ children, ...props }) => (
                <a {...props} target="_blank" rel="noopener noreferrer">
                  {children}
                </a>
              ),
              img: ({ alt }) => (
                <span>[Image: {alt || "external image hidden"}]</span>
              ),
            }}
          >
            {message.content}
          </ReactMarkdown>
        ) : message.status === "generating" ? (
          <span className="typing" aria-label="Generating">
            Thinking<span>•••</span>
          </span>
        ) : null}
        {message.status &&
          message.status !== "complete" &&
          message.status !== "generating" && (
            <p className="message-status">
              {message.status === "cancelled"
                ? "Generation stopped. Partial output kept."
                : "Response interrupted. Partial output kept."}
            </p>
          )}
      </div>
    </article>
  );
}
