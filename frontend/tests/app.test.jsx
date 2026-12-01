import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import App from "../src/App";
import ChatMessage from "../src/components/ChatMessage";

const key = "proxy_frontend-test-key-not-real";
const session = {
  auth_key: key,
  expires_at: "2027-01-01T00:00:00Z",
  user: { id: 1, username: "developer", email: "developer@example.com" },
};
const profile = {
  ...session.user,
  key_expires_at: session.expires_at,
  key_prefix: "proxy_fron",
  total_requests: 7,
  successful_requests: 5,
  failed_requests: 2,
  pending_requests: 0,
};
function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), { status, headers });
}
function setup(route = "/login", overrides = {}) {
  const fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (overrides[path]) return overrides[path](options);
    if (path.endsWith("/login")) return json(session);
    if (path.endsWith("/me")) return json(profile);
    if (path.endsWith("/regenerate-key"))
      return json({ ...session, auth_key: "proxy_rotated-test-key" });
    if (path.endsWith("/logout")) return json({ message: "Logout successful" });
    if (path.endsWith("/register"))
      return json({ message: "Registration successful" }, 201);
    throw new Error(`Unexpected path ${path}`);
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter initialEntries={[route]}>
      <App />
    </MemoryRouter>,
  );
  return { fetch, user: userEvent.setup() };
}
async function login(user) {
  await user.type(
    screen.getByLabelText("Email address"),
    "developer@example.com",
  );
  await user.type(screen.getByLabelText("Password"), "CorrectHorse42!");
  await user.click(screen.getByRole("button", { name: "Log in" }));
  await screen.findByText("Hello, developer", { exact: false });
}

it("opens the API guide, switches examples and copies placeholder credentials", async () => {
  const { user, fetch } = setup();
  await login(user);
  const write = vi.fn().mockResolvedValue();
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: write } });
  await user.click(screen.getAllByRole("link", { name: /API documentation/i })[0]);
  expect(screen.getByRole("heading", { name: "API documentation" })).toBeInTheDocument();
  expect(screen.queryByText(key, { exact: false })).not.toBeInTheDocument();
  const calls = fetch.mock.calls.length;
  await user.click(screen.getByRole("button", { name: "Copy endpoint" }));
  expect(write).toHaveBeenCalledWith("http://localhost:8000/api/v1/chat/completions");
  await user.click(screen.getAllByRole("tab", { name: "cURL" })[0]);
  expect(screen.getByRole("tab", { name: "cURL", selected: true })).toBeInTheDocument();
  await user.click(screen.getAllByRole("button", { name: "Copy code" })[2]);
  expect(write.mock.calls.at(-1)[0]).toContain("YOUR_API_KEY");
  expect(write.mock.calls.at(-1)[0]).not.toContain(key);
  expect(fetch.mock.calls.length).toBe(calls);
  await user.click(screen.getByRole("link", { name: "Back to Dashboard" }));
  expect(await screen.findByText("Hello, developer", { exact: false })).toBeInTheDocument();
});

it("renews an eligible expired key without changing its value", async () => {
  const expired = { ...session, expires_at: "2020-01-01T00:00:00Z" };
  const { user, fetch } = setup("/login", {
    "/api/v1/auth/login": () => json(expired),
    "/api/v1/users/me": () => json(profile),
    "/api/v1/auth/renew-key": (options) => options.method === "POST"
      ? json({ message: "API key renewed successfully", expires_at: "2099-01-01T00:00:00Z" })
      : json({ eligible: true }),
  });
  await login(user);
  await user.click(await screen.findByRole("button", { name: "Reuse API Key" }));
  await user.type(screen.getByLabelText("Confirm your password"), "CorrectHorse42!");
  await user.click(screen.getByRole("button", { name: "Confirm reuse" }));
  expect(await screen.findByText("API key renewed successfully")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Reuse API Key" })).not.toBeInTheDocument();
  const renewal = fetch.mock.calls.find(([url, options]) => url.endsWith("/renew-key") && options.method === "POST");
  expect(renewal[1].headers.Authorization).toBe(`Bearer ${key}`);
  await user.click(screen.getByRole("button", { name: "Show API key" }));
  expect(screen.getByLabelText("Proxy API key")).toHaveTextContent(key);
  expect(screen.queryByText("Limits and usage")).not.toBeInTheDocument();
  expect(screen.queryByText("Available models")).not.toBeInTheDocument();
  expect(screen.queryByText("Recent requests")).not.toBeInTheDocument();
});

it("allows signing out when the current key has expired", async () => {
  const { user } = setup("/login", {
    "/api/v1/auth/login": () => json({ ...session, expires_at: "2020-01-01T00:00:00Z" }),
    "/api/v1/auth/renew-key": () => json({ eligible: true }),
    "/api/v1/auth/logout": () => json({ error: { code: "INVALID_API_KEY", message: "Expired" } }, 401, { "X-Response-Origin": "proxy" }),
  });
  await login(user);
  await screen.findByRole("button", { name: "Reuse API Key" });
  await user.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
});

it("protects authenticated routes", async () => {
  setup("/dashboard");
  expect(
    await screen.findByRole("heading", { name: "Welcome back" }),
  ).toBeInTheDocument();
});

it("validates password confirmation, registers and redirects to login", async () => {
  const { user, fetch } = setup("/register");
  await user.type(screen.getByLabelText("Username"), "new_user");
  await user.type(screen.getByLabelText("Email address"), "new@example.com");
  await user.type(
    screen.getByLabelText("Password", { exact: true }),
    "CorrectHorse42!",
  );
  await user.type(screen.getByLabelText("Confirm password"), "WrongPassword");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(screen.getByRole("alert")).toHaveTextContent("do not match");
  expect(fetch).not.toHaveBeenCalled();
  await user.clear(screen.getByLabelText("Confirm password"));
  await user.type(screen.getByLabelText("Confirm password"), "CorrectHorse42!");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(
    await screen.findByRole("heading", { name: "Welcome back" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Your registration is successful. Please wait for administrator approval.");
});

it("enforces registration input constraints and toggles password visibility", async () => {
  const { user } = setup("/register");
  const username = screen.getByLabelText("Username");
  fireEvent.change(username, { target: { value: "x" } });
  expect(username.checkValidity()).toBe(false);
  const email = screen.getByLabelText("Email address");
  fireEvent.change(email, { target: { value: "invalid" } });
  expect(email.checkValidity()).toBe(false);
  const password = screen.getByLabelText("Password", { exact: true });
  expect(password).toHaveAttribute("minlength", "8");
  await user.click(screen.getByRole("button", { name: "Show password" }));
  expect(password).toHaveAttribute("type", "text");
});

it("shows duplicate-account and invalid-credentials messages", async () => {
  const { user } = setup("/login", {
    "/api/v1/auth/login": () =>
      json({ error: { message: "Invalid email or password." } }, 401),
  });
  await user.type(
    screen.getByLabelText("Email address"),
    "developer@example.com",
  );
  await user.type(screen.getByLabelText("Password"), "WrongPassword");
  await user.click(screen.getByRole("button", { name: "Log in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Invalid email or password",
  );
});

it("shows profile usage, key controls, rotation confirmation and updated examples", async () => {
  const { user, fetch } = setup();
  const write = vi.fn().mockResolvedValue();
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: write },
  });
  await login(user);
  expect(await screen.findByText("7")).toBeInTheDocument();
  expect(screen.getByText("5")).toBeInTheDocument();
  expect(screen.getByText("2")).toBeInTheDocument();
  const keyField = screen.getByLabelText("Proxy API key");
  expect(keyField).not.toHaveTextContent(key);
  await user.click(screen.getByRole("button", { name: "Show API key" }));
  expect(keyField).toHaveTextContent(key);
  await user.click(screen.getByRole("button", { name: "Hide API key" }));
  expect(keyField).not.toHaveTextContent(key);
  await user.click(screen.getByRole("button", { name: "Copy key" }));
  expect(write).toHaveBeenCalledWith(key);
  await user.click(screen.getByRole("button", { name: "Regenerate key" }));
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await user.click(
    screen.getByRole("button", { name: "Confirm regeneration" }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  expect(
    screen.getByText("proxy_rotated-test-key", { exact: false }),
  ).toBeInTheDocument();
  const meCalls = fetch.mock.calls.filter(([url]) => url.endsWith("/me"));
  expect(meCalls.at(-1)[1].headers.Authorization).toBe(
    "Bearer proxy_rotated-test-key",
  );
  await user.click(screen.getByRole("button", { name: "Sign out" }));
  expect(
    await screen.findByRole("heading", { name: "Welcome back" }),
  ).toBeInTheDocument();
  expect(fetch.mock.calls.some(([url]) => url.endsWith("/logout"))).toBe(true);
});

it("renders Markdown, highlights code and rejects unsafe HTML and URLs", () => {
  const { container } = render(
    <ChatMessage
      message={{
        role: "assistant",
        content:
          "**Bold**\n\n```python\nprint(1)\n```\n\n<script>alert(1)</script>\n\n[bad](javascript:alert(1))",
        status: "complete",
      }}
    />,
  );
  expect(screen.getByText("Bold").tagName).toBe("STRONG");
  expect(screen.getByRole("button", { name: "Copy code" })).toBeInTheDocument();
  expect(container.querySelector("script")).toBeNull();
  expect(container.querySelector("a")).not.toHaveAttribute(
    "href",
    expect.stringContaining("javascript:"),
  );
  expect(container.querySelector(".token")).not.toBeNull();
});

it("sends normal chat with context and clears the conversation", async () => {
  const { user, fetch } = setup("/login", {
    "/api/v1/chat/completions": () =>
      json({
        choices: [
          {
            message: { content: "Hello from DeepSeek" },
            finish_reason: "stop",
          },
        ],
      }),
  });
  await login(user);
  await user.click(screen.getByRole("link", { name: /Playground/ }));
  await user.click(screen.getByLabelText("Stream response"));
  await user.type(screen.getByLabelText("Message"), "Hello");
  await user.click(screen.getByRole("button", { name: "Send message" }));
  expect(await screen.findByText("Hello from DeepSeek")).toBeInTheDocument();
  await user.type(screen.getByLabelText("Message"), "Follow up");
  await user.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(
      fetch.mock.calls.filter(([url]) => url.endsWith("/completions")),
    ).toHaveLength(2),
  );
  const payload = JSON.parse(
    fetch.mock.calls.filter(([url]) => url.endsWith("/completions"))[1][1].body,
  );
  expect(payload.messages).toEqual([
    { role: "user", content: "Hello" },
    { role: "assistant", content: "Hello from DeepSeek" },
    { role: "user", content: "Follow up" },
  ]);
  await user.click(screen.getByRole("button", { name: "Clear chat" }));
  expect(
    await screen.findByRole("heading", { name: "What’s on your mind?" }),
  ).toBeInTheDocument();
});

it("stops active requests, preserves partial text, and aborts before clearing", async () => {
  let signal;
  const { user } = setup("/login", {
    "/api/v1/chat/completions": (options) => {
      signal = options.signal;
      return new Promise((resolve, reject) =>
        signal.addEventListener("abort", () =>
          reject(new DOMException("Aborted", "AbortError")),
        ),
      );
    },
  });
  await login(user);
  await user.click(screen.getByRole("link", { name: /Playground/ }));
  await user.type(screen.getByLabelText("Message"), "Hello");
  await user.click(screen.getByRole("button", { name: "Send message" }));
  await user.click(
    await screen.findByRole("button", { name: "Stop generation" }),
  );
  expect(signal.aborted).toBe(true);
  expect(
    await screen.findByText("Generation stopped. Partial output kept."),
  ).toBeInTheDocument();
  await user.type(screen.getByLabelText("Message"), "Second");
  await user.click(screen.getByRole("button", { name: "Send message" }));
  await screen.findByRole("button", { name: "Stop generation" });
  await user.click(screen.getByRole("button", { name: "Clear chat" }));
  expect(signal.aborted).toBe(true);
  expect(
    await screen.findByRole("heading", { name: "What’s on your mind?" }),
  ).toBeInTheDocument();
});

it("redirects on expired or revoked proxy keys", async () => {
  const { user } = setup("/login", {
    "/api/v1/users/me": () =>
      json({ error: { code: "INVALID_API_KEY", message: "Expired" } }, 401, {
        "X-Response-Origin": "proxy",
      }),
  });
  await user.type(
    screen.getByLabelText("Email address"),
    "developer@example.com",
  );
  await user.type(screen.getByLabelText("Password"), "CorrectHorse42!");
  await user.click(screen.getByRole("button", { name: "Log in" }));
  expect(
    await screen.findByRole("heading", { name: "Welcome back" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent(
    "expired or was revoked",
  );
});

it("shows an actual duplicate registration error", async () => {
  const { user } = setup("/register", {
    "/api/v1/auth/register": () =>
      json(
        { error: { message: "The username or email is already registered." } },
        409,
      ),
  });
  await user.type(screen.getByLabelText("Username"), "developer");
  await user.type(
    screen.getByLabelText("Email address"),
    "developer@example.com",
  );
  await user.type(
    screen.getByLabelText("Password", { exact: true }),
    "CorrectHorse42!",
  );
  await user.type(screen.getByLabelText("Confirm password"), "CorrectHorse42!");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "already registered",
  );
});

it.each(["stop", "navigate", "clear"])(
  "renders incremental SSE and aborts on %s",
  async (action) => {
    let signal;
    const { user } = setup("/login", {
      "/api/v1/chat/completions": (options) => {
        signal = options.signal;
        return new Response(
          new ReadableStream({
            start(controller) {
              controller.enqueue(
                new TextEncoder().encode(
                  'data: {"choices":[{"delta":{"content":"Partial streamed answer"}}]}\n\n',
                ),
              );
              signal.addEventListener("abort", () =>
                controller.error(new DOMException("Aborted", "AbortError")),
              );
            },
          }),
          { headers: { "Content-Type": "text/event-stream" } },
        );
      },
    });
    await login(user);
    await user.click(screen.getByRole("link", { name: /Playground/ }));
    await user.type(screen.getByLabelText("Message"), "Hello");
    await user.click(screen.getByRole("button", { name: "Send message" }));
    expect(
      await screen.findByText("Partial streamed answer"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Stop generation" }),
    ).toBeInTheDocument();
    if (action === "navigate") {
      await user.click(screen.getByRole("link", { name: /Overview/ }));
      expect(signal.aborted).toBe(true);
      await user.click(screen.getByRole("link", { name: /Playground/ }));
    } else {
      await user.click(
        screen.getByRole("button", {
          name: action === "stop" ? "Stop generation" : "Clear chat",
        }),
      );
    }
    expect(signal.aborted).toBe(true);
    if (action === "clear") {
      expect(
        await screen.findByRole("heading", { name: "What’s on your mind?" }),
      ).toBeInTheDocument();
      expect(
        screen.queryByText("Partial streamed answer"),
      ).not.toBeInTheDocument();
    } else {
      expect(
        await screen.findByText("Generation stopped. Partial output kept."),
      ).toBeInTheDocument();
      expect(screen.getByText("Partial streamed answer")).toBeInTheDocument();
    }
  },
);
