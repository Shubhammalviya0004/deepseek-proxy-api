import { describe, expect, it, vi } from "vitest";
import { createSSEParser, requestChat } from "../src/services/chat";
import { apiRequest } from "../src/services/api";

describe("SSE parser", () => {
  it("accepts CR-only event framing at EOF", () => {
    const events = [];
    const parser = createSSEParser((data) => events.push(data));
    parser.push("data: [DONE]\r\r");
    parser.finish();
    expect(events).toEqual(["[DONE]"]);
  });
  it("parses split events, CRLF, comments, multiple events and multiline data", () => {
    const events = [];
    const parser = createSSEParser((data) => events.push(data));
    parser.push(": heartbeat\r");
    parser.push("\n\r\ndata: hel");
    parser.push("lo\r\ndata: world\r");
    parser.push("\n\r\ndata: [DONE]\n\n");
    expect(events).toEqual(["hello\nworld", "[DONE]"]);
  });
  it("discards events without a framing boundary", () => {
    const receive = vi.fn();
    const parser = createSSEParser(receive);
    parser.push("data: unfinished");
    parser.finish();
    expect(receive).not.toHaveBeenCalled();
  });
});

function streamResponse(chunks) {
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(chunk);
        controller.close();
      },
    }),
    { headers: { "Content-Type": "text/event-stream" } },
  );
}

it("decodes UTF-8 split across byte chunks and separates reasoning", async () => {
  const text =
    'data: {"choices":[{"delta":{"reasoning_content":"Reason"}}]}\n\n' +
    'data: {"choices":[{"delta":{"content":"你好"}}]}\n\n' +
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n';
  const bytes = new TextEncoder().encode(text);
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        streamResponse([...bytes].map((byte) => new Uint8Array([byte]))),
      ),
  );
  const deltas = [];
  await requestChat({
    key: "test",
    messages: [],
    stream: true,
    onDelta: (delta) => deltas.push(delta),
  });
  expect(deltas.map((x) => x.content).join("")).toBe("你好");
  expect(deltas.map((x) => x.reasoning).join("")).toBe("Reason");
});

it("emits content before the stream is complete", async () => {
  let push, close;
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(
        new ReadableStream({
          start(controller) {
            push = (text) => controller.enqueue(new TextEncoder().encode(text));
            close = () => controller.close();
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      ),
    ),
  );
  const delta = vi.fn();
  const task = requestChat({ stream: true, messages: [], onDelta: delta });
  push('data: {"choices":[{"delta":{"content":"First"}}]}\n\n');
  await vi.waitFor(() =>
    expect(delta).toHaveBeenCalledWith({ content: "First", reasoning: "" }),
  );
  push("data: [DONE]\n\n");
  close();
  await task;
});

it("detects missing markers and keeps already delivered text", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        streamResponse([
          new TextEncoder().encode(
            'data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n',
          ),
        ]),
      ),
  );
  const delta = vi.fn();
  await expect(
    requestChat({ stream: true, messages: [], onDelta: delta }),
  ).rejects.toThrow("before completion");
  expect(delta).toHaveBeenCalledWith({ content: "Partial", reasoning: "" });
});

it("supports normal JSON and flags truncated completions", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          choices: [
            {
              message: { content: "Short", reasoning_content: "Separate" },
              finish_reason: "length",
            },
          ],
        }),
      ),
    ),
  );
  const delta = vi.fn();
  await expect(
    requestChat({ stream: false, messages: [], onDelta: delta }),
  ).rejects.toThrow("length");
  expect(delta).toHaveBeenCalledWith({
    content: "Short",
    reasoning: "Separate",
  });
});

it.each([
  [401, "proxy", "INVALID_API_KEY", true],
  [401, "deepseek", "invalid_api_key", false],
  [429, "proxy", "RATE_LIMITED", false],
  [503, "proxy", "UPSTREAM_UNAVAILABLE", false],
])(
  "only invalidates confirmed proxy auth failures (%s, %s)",
  async (status, origin, code, invalidates) => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ error: { code, message: "Failure" } }), {
          status,
          headers: { "X-Response-Origin": origin },
        }),
      ),
    );
    const clear = vi.fn();
    await expect(apiRequest("/test", { onAuthFailure: clear })).rejects.toThrow(
      "Failure",
    );
    expect(clear).toHaveBeenCalledTimes(invalidates ? 1 : 0);
  },
);

it("does not invalidate sessions on network failures or automatically retry", async () => {
  const fetch = vi.fn().mockRejectedValue(new TypeError("Network failed"));
  vi.stubGlobal("fetch", fetch);
  const clear = vi.fn();
  await expect(apiRequest("/test", { onAuthFailure: clear })).rejects.toThrow(
    "Cannot connect to the API",
  );
  expect(clear).not.toHaveBeenCalled();
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("preserves request cancellation instead of reporting a connection failure", async () => {
  const aborted = new DOMException("Aborted", "AbortError");
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(aborted));
  await expect(apiRequest("/test")).rejects.toBe(aborted);
});
