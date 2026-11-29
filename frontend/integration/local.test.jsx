import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it } from "vitest";
import App from "../src/App";

it("completes UI → real HTTP → FastAPI → SQLite lifecycle without DeepSeek credentials", async () => {
  // Requires the credential-free test server: python -m tests.integration_server
  // No Fetch mocks: this is DOM integration over loopback, not a browser layout/CORS test.
  const user = userEvent.setup();
  const suffix = crypto.randomUUID().replace(/-/g, "").slice(0, 10);
  const email = `integration_${suffix}@example.com`;
  const password = "IntegrationPassword42!";
  render(
    <MemoryRouter initialEntries={["/register"]}>
      <App />
    </MemoryRouter>,
  );
  await user.type(screen.getByLabelText("Username"), `integration_${suffix}`);
  await user.type(screen.getByLabelText("Email address"), email);
  await user.type(screen.getByLabelText("Password", { exact: true }), password);
  await user.type(screen.getByLabelText("Confirm password"), password);
  await user.click(screen.getByRole("button", { name: "Create account" }));
  await screen.findByRole("heading", { name: "Welcome back" });
  await user.type(screen.getByLabelText("Email address"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Log in" }));
  await screen.findByText(`Hello, integration_${suffix}`, { exact: false });
  await user.click(screen.getByRole("button", { name: "Show API key" }));
  const oldKey = screen.getByLabelText("Proxy API key").textContent;
  expect(oldKey).toMatch(/^proxy_[\w-]{43}$/);
  await user.click(screen.getByRole("link", { name: /Playground/ }));
  await user.type(
    screen.getByLabelText("Message"),
    "This request must return a configuration error, without contacting DeepSeek.",
  );
  await user.click(screen.getByRole("button", { name: "Send message" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Configure the backend DEEPSEEK_API_KEY",
  );
  await user.click(screen.getByRole("link", { name: /Overview/ }));
  await waitFor(() => expect(screen.getAllByText("1")).toHaveLength(2));
  await user.click(screen.getByRole("button", { name: "Regenerate key" }));
  await user.click(
    screen.getByRole("button", { name: "Confirm regeneration" }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  await user.click(screen.getByRole("button", { name: "Show API key" }));
  const newKey = screen.getByLabelText("Proxy API key").textContent;
  expect(newKey).not.toBe(oldKey);
  const oldResult = await fetch("http://127.0.0.1:8001/api/v1/users/me", {
    headers: { Authorization: `Bearer ${oldKey}` },
  });
  expect(oldResult.status).toBe(401);
  await user.click(screen.getByRole("button", { name: "Sign out" }));
  await screen.findByRole("heading", { name: "Welcome back" });
  const afterLogout = await fetch("http://127.0.0.1:8001/api/v1/users/me", {
    headers: { Authorization: `Bearer ${newKey}` },
  });
  expect(afterLogout.status).toBe(200);
  await user.type(screen.getByLabelText("Email address"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Log in" }));
  await screen.findByText(`Hello, integration_${suffix}`, { exact: false });
  await user.click(screen.getByRole("button", { name: "Show API key" }));
  expect(screen.getByLabelText("Proxy API key")).toHaveTextContent(newKey);
});
