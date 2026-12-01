import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import App from "../src/App";

it("authenticates an administrator and approves a pending user", async () => {
  let pending = true;
  const fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(url).pathname;
    let result;
    if (path === "/api/v1/admin/auth/login") result = { access_token: "test-session" };
    else if (path === "/api/v1/admin/alerts") result = { unresolved: 0, items: [], total: 0 };
    else if (path === "/api/v1/admin/dashboard") result = { users: { pending: pending ? 1 : 0 }, total_users: 1, active_keys: 0, total_requests: 0, successful_requests: 0, pending_requests: 0, failed_requests: 0 };
    else if (path === "/api/v1/admin/users/pending") result = pending ? [{ id: 1, username: "alice", email: "alice@example.com", created_at: "2026-01-15T12:00:00Z", approval_status: "pending" }] : [];
    else if (path === "/api/v1/admin/users/1/approve" && options.method === "POST") { pending = false; result = { id: 1, approval_status: "approved" }; }
    else throw new Error(`Unexpected path ${path}`);
    return new Response(JSON.stringify(result), { status: 200 });
  });
  vi.stubGlobal("fetch", fetch);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/admin/login"]}><App /></MemoryRouter>);
  await user.type(screen.getByLabelText("Email"), "admin@example.com");
  await user.type(screen.getByLabelText("Password"), "ExamplePassword42!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Overview" });
  await screen.findByRole("heading", { name: "User Management" });
  expect(screen.getByRole("region", { name: "User Management" })).toHaveTextContent("Total Users1");
  expect(screen.getByRole("region", { name: "API Activity" })).toHaveTextContent("Total Requests0");
  expect(screen.getByRole("region", { name: "System Alerts" })).toHaveTextContent("Unresolved Alerts");
  const dashboardCalls = fetch.mock.calls.filter(([url]) => url.endsWith("/admin/dashboard")).length;
  await user.click(screen.getByRole("button", { name: "Refresh" }));
  await waitFor(() => expect(fetch.mock.calls.filter(([url]) => url.endsWith("/admin/dashboard")).length).toBeGreaterThan(dashboardCalls));
  await user.click(screen.getByRole("link", { name: /Pending approvals/ }));
  await screen.findByText("alice@example.com");
  expect(screen.getByRole("table")).toHaveTextContent("alice");
  expect(screen.getByRole("columnheader", { name: "Registration date" })).toBeTruthy();
  expect(screen.getByRole("region", { name: "Pending registrations summary" })).toHaveTextContent("1");
  expect(screen.getByLabelText("From (UTC)")).toBeTruthy();
  expect(screen.getByLabelText("Through (UTC)")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Approval History CSV" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Pending Users CSV" })).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Approve" }));
  await waitFor(() => expect(screen.getByText("No pending approvals")).toBeTruthy());
  expect(screen.getByRole("region", { name: "Pending registrations summary" })).toHaveTextContent("0");
  expect(window.confirm).toHaveBeenCalledWith("approve account alice?");
  expect(fetch.mock.calls.some(([url, options]) => url.endsWith("/users/1/approve") && options.headers.Authorization === "Bearer test-session")).toBe(true);
});

it("preserves rejection confirmation and reason for a pending registration", async () => {
  let pending = true;
  const fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(url).pathname;
    let result;
    if (path === "/api/v1/admin/auth/login") result = { access_token: "test-session" };
    else if (path === "/api/v1/admin/alerts") result = { unresolved: 0, items: [], total: 0 };
    else if (path === "/api/v1/admin/dashboard") result = { users: { pending: 1 }, total_users: 1, active_keys: 0, total_requests: 0, successful_requests: 0, failed_requests: 0 };
    else if (path === "/api/v1/admin/users/pending") result = pending ? [{ id: 1, username: "alice", email: "alice@example.com", created_at: "2026-01-15T12:00:00Z", approval_status: "pending" }] : [];
    else if (path === "/api/v1/admin/users/1/reject" && options.method === "POST") { pending = false; result = {}; }
    else throw new Error(`Unexpected path ${path}`);
    return new Response(JSON.stringify(result), { status: 200 });
  });
  vi.stubGlobal("fetch", fetch);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  vi.spyOn(window, "prompt").mockReturnValue("Not eligible");
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/admin/login"]}><App /></MemoryRouter>);
  await user.type(screen.getByLabelText("Email"), "admin@example.com");
  await user.type(screen.getByLabelText("Password"), "ExamplePassword42!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Overview" });
  await user.click(screen.getByRole("link", { name: /Pending approvals/ }));
  await user.click(await screen.findByRole("button", { name: "Reject" }));
  await screen.findByText("No pending approvals");
  expect(window.confirm).toHaveBeenCalledWith("reject account alice?");
  const call = fetch.mock.calls.find(([url]) => url.endsWith("/users/1/reject"));
  expect(JSON.parse(call[1].body)).toEqual({ reason: "Not eligible" });
});

it("displays users in IST and sends IST export boundaries as UTC", async () => {
  const fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(url).pathname;
    let result;
    if (path === "/api/v1/admin/auth/login") result = { access_token: "test-session" };
    else if (path === "/api/v1/admin/alerts") result = { unresolved: 0, items: [], total: 0 };
    else if (path === "/api/v1/admin/dashboard") result = { users: {}, total_users: 1, active_keys: 0, total_requests: 0, successful_requests: 0, failed_requests: 0 };
    else if (path === "/api/v1/admin/users/pending") result = [];
    else if (path === "/api/v1/admin/users") result = { total: 1, items: [{ id: 1, username: "alice", email: "alice@example.com", approval_status: "approved", is_active: true, created_at: "2026-11-30T05:17:00Z" }] };
    else if (path === "/api/v1/admin/reports/users.csv") return new Response("id\n1\n", { status: 200 });
    else throw new Error(`Unexpected path ${path}`);
    return new Response(JSON.stringify(result), { status: 200 });
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:test"), revokeObjectURL: vi.fn() }));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/admin/login"]}><App /></MemoryRouter>);
  await user.type(screen.getByLabelText("Email"), "admin@example.com");
  await user.type(screen.getByLabelText("Password"), "ExamplePassword42!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Overview" });
  await user.click(screen.getByRole("link", { name: "Users" }));
  const row = (await screen.findByText("alice@example.com")).closest("tr");
  expect(within(row).getByText("Active")).toBeTruthy();
  expect(within(row).getByText("approved")).toBeTruthy();
  expect(within(row).getByText(/30 Nov 2026, 10:47 AM IST/i)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("From (IST)"), { target: { value: "2026-11-30" } });
  fireEvent.change(screen.getByLabelText("Through (IST)"), { target: { value: "2026-11-30" } });
  await user.click(screen.getByRole("button", { name: "Export CSV" }));
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes("/reports/users.csv"))).toBe(true));
  const exportUrl = new URL(fetch.mock.calls.find(([url]) => url.includes("/reports/users.csv"))[0]);
  expect(exportUrl.searchParams.get("start")).toBe("2026-11-29T18:30:00.000Z");
  expect(exportUrl.searchParams.get("end")).toBe("2026-11-30T18:30:00.000Z");
});

it("displays masked key metadata, preserves revoke, and exports IST dates", async () => {
  let revoked = false;
  const fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(url).pathname;
    let result;
    if (path === "/api/v1/admin/auth/login") result = { access_token: "test-session" };
    else if (path === "/api/v1/admin/alerts") result = { unresolved: 0, items: [], total: 0 };
    else if (path === "/api/v1/admin/dashboard") result = { users: {}, total_users: 1, active_keys: 1, total_requests: 0, successful_requests: 0, failed_requests: 0 };
    else if (path === "/api/v1/admin/users/pending") result = [];
    else if (path === "/api/v1/admin/api-keys") result = { total: 2, items: [
      { id: 1, user_id: 7, username: "alice", key_prefix: "proxy_abcd", created_at: "2026-11-30T13:45:00Z", expires_at: "2026-12-01T13:45:00Z", last_used_at: null, revoked_at: null, status: revoked ? "revoked" : "active" },
      { id: 2, user_id: 7, username: "alice", key_prefix: "proxy_efgh", created_at: "2026-01-01T00:00:00Z", expires_at: "2026-02-01T00:00:00Z", last_used_at: null, revoked_at: null, status: "expired" },
    ] };
    else if (path === "/api/v1/admin/api-keys/1/revoke" && options.method === "POST") { revoked = true; result = {}; }
    else if (path === "/api/v1/admin/reports/keys.csv") return new Response("id\n1\n", { status: 200 });
    else throw new Error(`Unexpected path ${path}`);
    return new Response(JSON.stringify(result), { status: 200 });
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:test"), revokeObjectURL: vi.fn() }));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/admin/login"]}><App /></MemoryRouter>);
  await user.type(screen.getByLabelText("Email"), "admin@example.com");
  await user.type(screen.getByLabelText("Password"), "ExamplePassword42!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Overview" });
  await user.click(screen.getByRole("link", { name: "API keys" }));
  expect(await screen.findByRole("heading", { name: "API Keys" })).toBeTruthy();
  const row = (await screen.findByText("proxy_abcd")).closest("tr");
  expect(within(row).getByText(/30 Nov 2026, 07:15 PM IST/i)).toBeTruthy();
  expect(within(row).getAllByText("—")).toHaveLength(2);
  expect(screen.getByText("expired")).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "Revoke" })).toHaveLength(1);
  fireEvent.change(screen.getByLabelText("From (IST)"), { target: { value: "2026-11-30" } });
  fireEvent.change(screen.getByLabelText("Through (IST)"), { target: { value: "2026-11-30" } });
  await user.click(screen.getByRole("button", { name: "Export CSV" }));
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes("/reports/keys.csv"))).toBe(true));
  const exportUrl = new URL(fetch.mock.calls.find(([url]) => url.includes("/reports/keys.csv"))[0]);
  expect(exportUrl.searchParams.get("start")).toBe("2026-11-29T18:30:00.000Z");
  expect(exportUrl.searchParams.get("end")).toBe("2026-11-30T18:30:00.000Z");
  await user.click(within(row).getByRole("button", { name: "Revoke" }));
  await screen.findByText("revoked");
  expect(window.confirm).toHaveBeenCalledWith("Revoke key proxy_abcd? Existing integrations will stop working.");
  expect(screen.getByText("proxy_abcd")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
});

it("shows request details without another request and preserves unavailable usage", async () => {
  const requestId = "req_12345678901234567890123456789012";
  const fetch = vi.fn(async (url) => {
    const path = new URL(url).pathname;
    let result;
    if (path === "/api/v1/admin/auth/login") result = { access_token: "test-session" };
    else if (path === "/api/v1/admin/alerts") result = { unresolved: 0, items: [], total: 0 };
    else if (path === "/api/v1/admin/dashboard") result = { users: {}, total_users: 1, active_keys: 1, total_requests: 1, successful_requests: 0, failed_requests: 1 };
    else if (path === "/api/v1/admin/users/pending") result = [];
    else if (path === "/api/v1/admin/requests") result = { total: 1, items: [{ request_id: requestId, user_id: 7, api_key_id: 5, requested_at: "2026-11-30T13:46:00Z", status_code: 200, duration_ms: 4969, is_streaming: true, completion_status: "interrupted", requested_model: "deepseek-flash", upstream_model: null, prompt_tokens: null, completion_tokens: null, total_tokens: null, cache_hit_tokens: null, cache_miss_tokens: null, reasoning_tokens: null, usage_status: "unavailable", estimated_cost: null, cost_currency: null }] };
    else if (path === "/api/v1/admin/reports/requests.csv") return new Response("request_id\n", { status: 200 });
    else throw new Error(`Unexpected path ${path}`);
    return new Response(JSON.stringify(result), { status: 200 });
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:test"), revokeObjectURL: vi.fn() }));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: vi.fn().mockResolvedValue() } });
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/admin/login"]}><App /></MemoryRouter>);
  await user.type(screen.getByLabelText("Email"), "admin@example.com");
  await user.type(screen.getByLabelText("Password"), "ExamplePassword42!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Overview" });
  await user.click(screen.getByRole("link", { name: "Requests" }));
  const abbreviated = await screen.findByText(`${requestId.slice(0, 15)}…`);
  const row = abbreviated.closest("tr");
  expect(within(row).getByText("200")).toHaveClass("requests-warning");
  expect(within(row).getByText("interrupted")).toBeTruthy();
  expect(within(row).getByText("4.969 s")).toBeTruthy();
  expect(within(row).getByText("Streaming")).toBeTruthy();
  expect(within(row).getByText(/30 Nov 2026, 07:16 PM IST/i)).toBeTruthy();
  const count = fetch.mock.calls.length;
  await user.click(within(row).getByRole("button", { name: "View Details" }));
  const details = screen.getByRole("region", { name: "Request details" });
  expect(within(details).getByText(requestId)).toBeTruthy();
  expect(within(details).getByText("unavailable")).toBeTruthy();
  expect(fetch.mock.calls.length).toBe(count);
  await user.click(within(details).getByRole("button", { name: "Copy Request ID" }));
  expect(await navigator.clipboard.readText()).toBe(requestId);
  fireEvent.change(screen.getByLabelText("From (IST)"), { target: { value: "2026-11-30" } });
  fireEvent.change(screen.getByLabelText("Through (IST)"), { target: { value: "2026-11-30" } });
  await user.click(screen.getByRole("button", { name: "Export CSV" }));
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes("/reports/requests.csv"))).toBe(true));
  const exportUrl = new URL(fetch.mock.calls.find(([url]) => url.includes("/reports/requests.csv"))[0]);
  expect(exportUrl.searchParams.get("start")).toBe("2026-11-29T18:30:00.000Z");
  expect(exportUrl.searchParams.get("end")).toBe("2026-11-30T18:30:00.000Z");
});
