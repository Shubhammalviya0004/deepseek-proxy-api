import { useState } from "react";
import { Check, Copy } from "lucide-react";
import SyntaxHighlighter from "react-syntax-highlighter/dist/esm/prism-light";
import javascript from "react-syntax-highlighter/dist/esm/languages/prism/javascript";
import python from "react-syntax-highlighter/dist/esm/languages/prism/python";
import bash from "react-syntax-highlighter/dist/esm/languages/prism/bash";
import json from "react-syntax-highlighter/dist/esm/languages/prism/json";
import powershell from "react-syntax-highlighter/dist/esm/languages/prism/powershell";
import { vscDarkPlus } from "react-syntax-highlighter/dist/esm/styles/prism";
import { copyText } from "../services/api";

for (const [name, language] of Object.entries({
  javascript,
  python,
  bash,
  json,
  powershell,
}))
  SyntaxHighlighter.registerLanguage(name, language);

export default function CodeBlock({ code, language = "bash", label }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  async function copy() {
    try {
      await copyText(code);
      setCopied(true);
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <div className="code-block">
      <div className="code-toolbar">
        <span>{label || language}</span>
        <button onClick={copy} aria-label="Copy code">
          {copied ? <Check size={15} /> : <Copy size={15} />}{" "}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <SyntaxHighlighter
        language={language}
        style={vscDarkPlus}
        customStyle={{
          margin: 0,
          padding: "1.4rem",
          background: "#111a2b",
          fontSize: ".86rem",
        }}
        wrapLongLines
      >
        {code}
      </SyntaxHighlighter>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
