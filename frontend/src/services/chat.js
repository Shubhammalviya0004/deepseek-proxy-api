import { apiRequest } from "./api";

export class IncompleteStreamError extends Error {}

export function createSSEParser(onData) {
  let buffer = "";
  let data = [];
  function line(text) {
    if (text === "") {
      if (data.length) onData(data.join("\n"));
      data = [];
    } else if (text.startsWith("data:")) {
      data.push(text.slice(5).replace(/^ /, ""));
    }
  }
  return {
    push(text) {
      buffer += text;
      // Keep a trailing CR until the next chunk so split CRLF pairs are one newline.
      let match;
      while ((match = /\r\n|\n|\r(?!$)/.exec(buffer))) {
        line(buffer.slice(0, match.index));
        buffer = buffer.slice(match.index + match[0].length);
      }
    },
    finish() {
      // A final CR is a valid SSE line ending, including a CR-only blank boundary.
      if (buffer.endsWith("\r")) line(buffer.slice(0, -1));
      // Incomplete events are discarded, as required by the SSE framing rules.
      buffer = "";
      data = [];
    },
  };
}

export async function requestChat({
  key,
  messages,
  stream,
  signal,
  onDelta,
  onAuthFailure,
}) {
  const response = await apiRequest("/api/v1/chat/completions", {
    key,
    body: { messages, stream },
    signal,
    method: "POST",
    onAuthFailure,
  });
  if (!stream) {
    const result = await response.json();
    const choice = result.choices?.[0];
    if (!choice?.message)
      throw new IncompleteStreamError(
        "The response did not contain an answer.",
      );
    onDelta({
      content: choice.message.content || "",
      reasoning: choice.message.reasoning_content || "",
    });
    if (choice.finish_reason && choice.finish_reason !== "stop")
      throw new IncompleteStreamError(
        `Response ended: ${choice.finish_reason}.`,
      );
    return;
  }
  if (
    !response.body ||
    !response.headers.get("Content-Type")?.includes("text/event-stream")
  ) {
    throw new IncompleteStreamError(
      "The server did not return an event stream.",
    );
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let done = false,
    finishReason = null;
  const parser = createSSEParser((data) => {
    if (data.trim() === "[DONE]") {
      done = true;
      return;
    }
    const event = JSON.parse(data);
    if (event.error)
      throw new IncompleteStreamError("DeepSeek interrupted the response.");
    const choice = event.choices?.[0];
    if (choice?.finish_reason) finishReason = choice.finish_reason;
    if (choice?.delta)
      onDelta({
        content: choice.delta.content || "",
        reasoning: choice.delta.reasoning_content || "",
      });
  });
  try {
    while (true) {
      const { value, done: ended } = await reader.read();
      if (ended) break;
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.finish();
    if (!done)
      throw new IncompleteStreamError(
        "The connection ended before completion. Partial output is preserved.",
      );
    if (finishReason && finishReason !== "stop")
      throw new IncompleteStreamError(
        `Response ended: ${finishReason}. Partial output is preserved.`,
      );
  } finally {
    try {
      await reader.cancel();
    } finally {
      reader.releaseLock();
    }
  }
}
