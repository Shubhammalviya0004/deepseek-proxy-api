import { useEffect, useRef, useState } from "react";
import { Braces, Lightbulb, Send, Square, Trash2, Waves } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { requestChat } from "../services/chat";
import ChatMessage from "../components/ChatMessage";

export default function Chat() {
  const { session, messages, setMessages, invalidate } = useAuth();
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [stream, setStream] = useState(true);
  const [error, setError] = useState("");
  const controller = useRef(null);
  const end = useRef(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      controller.current?.abort();
    };
  }, []);
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages]);
  function stop() {
    controller.current?.abort();
  }
  function clear() {
    stop();
    setMessages([]);
    setError("");
  }
  async function send(event) {
    event?.preventDefault();
    if (controller.current || !prompt.trim()) return;
    const content = prompt.trim();
    const id = crypto.randomUUID();
    const history = messages
      .filter(
        (m) =>
          m.role === "user" ||
          (m.role === "assistant" && m.status === "complete"),
      )
      .map(({ role, content }) => ({ role, content }))
      .filter((m) => m.content);
    const user = { id: crypto.randomUUID(), role: "user", content };
    const next = [
      ...messages,
      user,
      {
        id,
        role: "assistant",
        content: "",
        reasoning: "",
        status: "generating",
      },
    ];
    setMessages(next);
    setPrompt("");
    setBusy(true);
    setError("");
    const active = new AbortController();
    controller.current = active;
    const update = (changes) =>
      setMessages((current) =>
        current.map((m) => (m.id === id ? { ...m, ...changes } : m)),
      );
    try {
      await requestChat({
        key: session.auth_key,
        messages: [...history, { role: "user", content }],
        stream,
        signal: active.signal,
        onAuthFailure: invalidate,
        onDelta: ({ content, reasoning }) =>
          setMessages((current) =>
            current.map((m) =>
              m.id === id
                ? {
                    ...m,
                    content: m.content + content,
                    reasoning: m.reasoning + reasoning,
                  }
                : m,
            ),
          ),
      });
      update({ status: "complete" });
    } catch (e) {
      update({ status: e.name === "AbortError" ? "cancelled" : "interrupted" });
      if (mounted.current && e.name !== "AbortError")
        setError(
          e.message || "Connection failed. Check the backend and try again.",
        );
    } finally {
      controller.current = null;
      if (mounted.current) setBusy(false);
    }
  }
  const suggestions = [
    [
      Braces,
      "Build something",
      "Write a Python function that groups a list of words by their first letter.",
    ],
    [
      Lightbulb,
      "Understand an idea",
      "Explain how asynchronous programming works with a practical example.",
    ],
  ];
  return (
    <div className="chat-page">
      <div className="chat-heading">
        <div>
          <h1>Playground</h1>
          <p>A space to think, explore, and create with DeepSeek.</p>
        </div>
        <button
          className="button secondary"
          onClick={clear}
          disabled={!messages.length}
        >
          <Trash2 size={16} /> Clear chat
        </button>
      </div>
      <div
        className="chat-conversation"
        aria-label="Conversation"
        aria-busy={busy}
      >
        {messages.length === 0 ? (
          <div className="chat-welcome">
            <span className="welcome-symbol">
              <Waves size={37} />
            </span>
            <span className="eyebrow muted">YOUR NEXT IDEA STARTS HERE</span>
            <h2>What’s on your mind?</h2>
            <p>Ask a question. Explore a possibility. Make something useful.</p>
            <div className="suggestions">
              {suggestions.map(([Icon, title, text]) => (
                <button key={title} onClick={() => setPrompt(text)}>
                  <Icon size={21} />
                  <strong>{title}</strong>
                  <span>{text}</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((message) => (
            <ChatMessage key={message.id} message={message} />
          ))
        )}
        <div ref={end} />
      </div>
      <div className="composer-area">
        {error && (
          <div className="error-box" role="alert">
            {error}
          </div>
        )}
        <form className="composer" onSubmit={send}>
          <textarea
            aria-label="Message"
            placeholder="Message DeepSeek…"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={busy}
            rows={2}
            maxLength={50000}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                send(e);
              }
            }}
          />
          <div className="composer-controls">
            <label className="check-label">
              <input
                type="checkbox"
                checked={stream}
                disabled={busy}
                onChange={(e) => setStream(e.target.checked)}
              />{" "}
              Stream response
            </label>
            {busy ? (
              <button
                className="button stop-button"
                type="button"
                onClick={stop}
              >
                <Square size={14} /> Stop generation
              </button>
            ) : (
              <button className="button primary" disabled={!prompt.trim()}>
                <Send size={16} /> Send message
              </button>
            )}
          </div>
        </form>
        <p className="composer-note">
          AI can make mistakes. Conversations stay in memory for this session.
        </p>
      </div>
    </div>
  );
}
