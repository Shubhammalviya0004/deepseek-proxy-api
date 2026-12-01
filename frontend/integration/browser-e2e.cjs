/* Local-only browser smoke test. Requires tests.browser_server and Vite on port 5174.
   The backend has a temporary database and a mocked upstream, not production data. */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH, headless: true });
  const userContext = await browser.newContext();
  const adminContext = await browser.newContext();
  const user = await userContext.newPage();
  const admin = await adminContext.newPage();
  const base = "http://127.0.0.1:5174";
  const email = "browser-user@example.com", password = "BrowserTestOnly42!";
  try {
    await user.goto(`${base}/register`);
    await user.getByLabel("Username").fill("browser_user");
    await user.getByLabel("Email address").fill(email);
    await user.getByLabel("Password", { exact: true }).fill(password);
    await user.getByLabel("Confirm password").fill(password);
    await user.getByRole("button", { name: "Create account" }).click();
    await user.getByText("Your registration is successful. Please wait for administrator approval.").waitFor();
    await user.getByLabel("Email address").fill(email);
    await user.getByLabel("Password", { exact: true }).fill(password);
    await user.getByRole("button", { name: "Log in" }).click();
    await user.getByRole("alert").getByText("Your registration is successful. Please wait for administrator approval.").waitFor();

    await admin.goto(`${base}/admin/login`);
    await admin.getByLabel("Email").fill("browser-admin@example.com");
    await admin.getByLabel("Password").fill(password);
    await admin.getByRole("button", { name: "Sign in" }).click();
    await admin.getByRole("heading", { name: "Overview" }).waitFor();
    await admin.getByRole("link", { name: /Pending approvals/ }).click();
    const pending = admin.getByRole("row").filter({ hasText: email });
    await pending.waitFor();
    const userId = await pending.locator("td").first().innerText();
    admin.once("dialog", (dialog) => dialog.accept());
    await pending.getByRole("button", { name: "Approve" }).click();
    await pending.waitFor({ state: "detached" });

    await user.getByRole("button", { name: "Log in" }).click();
    await user.getByText("Hello, browser_user", { exact: false }).waitFor();
    await user.getByRole("button", { name: "Show API key" }).click();
    const proxyKey = await user.getByLabel("Proxy API key").innerText();
    await user.getByRole("link", { name: /Playground/ }).click();
    await user.getByLabel("Message").fill("Hello from the browser test");
    await user.getByRole("button", { name: "Send message" }).click();
    await user.getByText("Mock answer").waitFor();
    await user.getByRole("button", { name: "Send message" }).waitFor();

    await admin.getByRole("link", { name: "Token analytics" }).click();
    try {
      await admin.getByText("6 tokens (1 requests)", { exact: false }).waitFor({ timeout: 5000 });
    } catch (error) {
      console.error("Token page text:", await admin.locator("body").innerText());
      throw error;
    }
    await admin.getByRole("link", { name: "Limits & quotas" }).click();
    await admin.getByRole("heading", { name: "Global defaults" }).waitFor();
    const [quotaDownload] = await Promise.all([admin.waitForEvent("download"), admin.getByRole("button", { name: "Export quota CSV" }).click()]);
    const quotaCsv = await fs.readFile(await quotaDownload.path(), "utf8");
    assert.match(quotaCsv, /daily_tokens_reserved/);
    assert.match(quotaCsv, new RegExp(`(?:^|\\r?\\n)${userId},`));
    await admin.getByLabel("User ID").fill(userId);
    await admin.getByRole("button", { name: "Load" }).click();
    const quotaForm = admin.locator("form").filter({ has: admin.getByRole("heading", { name: `User ${userId}` }) });
    await quotaForm.getByLabel("Daily admitted requests").fill("1");
    admin.once("dialog", (dialog) => dialog.accept());
    await quotaForm.getByRole("button", { name: "Save overrides" }).click();
    await admin.getByText('"daily_requests":1', { exact: false }).first().waitFor();
    const chat = (model = "deepseek-flash") => user.request.post("http://127.0.0.1:8002/api/v1/chat/completions", { headers: { Authorization: `Bearer ${proxyKey}` }, data: { prompt: "Browser quota check", model } });
    assert.equal((await chat()).status(), 429);

    await quotaForm.getByLabel("Daily admitted requests").fill("");
    await quotaForm.getByLabel("Daily tokens").fill("1000");
    await quotaForm.getByLabel("Maximum output tokens").fill("100");
    admin.once("dialog", (dialog) => dialog.accept());
    await quotaForm.getByRole("button", { name: "Save overrides" }).click();
    await admin.getByText('"daily_requests":null', { exact: false }).first().waitFor();
    assert.equal((await chat()).status(), 429);
    await quotaForm.getByLabel("Daily tokens").fill("");
    await quotaForm.getByLabel("Daily estimated spending (USD)").fill("0.1");
    admin.once("dialog", (dialog) => dialog.accept());
    await quotaForm.getByRole("button", { name: "Save overrides" }).click();
    await admin.getByText('"daily_spend":"0.1"', { exact: false }).first().waitFor();
    assert.equal((await chat()).status(), 503); // No configured provider pricing.
    await quotaForm.getByLabel("Daily estimated spending (USD)").fill("");
    admin.once("dialog", (dialog) => dialog.accept());
    await quotaForm.getByRole("button", { name: "Save overrides" }).click();
    await admin.getByText('"daily_spend":null', { exact: false }).first().waitFor();
    await admin.getByRole("link", { name: "Models" }).click();
    const modelForm = admin.locator("form").filter({ has: admin.getByRole("heading", { name: "Per-user model permission" }) });
    await modelForm.getByLabel("User ID").fill(userId);
    await modelForm.getByLabel("Allow").selectOption("false");
    admin.once("dialog", (dialog) => dialog.accept());
    await modelForm.getByRole("button", { name: "Save permission" }).click();
    await admin.getByRole("link", { name: "Audit logs" }).click();
    await admin.getByText("user_model_permission").waitFor();
    await admin.getByLabel("Export through (UTC)").fill("2000-01-01");
    const [download] = await Promise.all([admin.waitForEvent("download"), admin.getByRole("button", { name: /Export CSV/ }).click()]);
    const csv = await fs.readFile(await download.path(), "utf8");
    assert.match(csv, /admin_id,action/);
    assert.doesNotMatch(csv, /user_model_permission/);
    assert.equal((await chat()).status(), 403);

    await admin.getByRole("link", { name: "Alerts" }).click();
    await admin.getByText("pending_registration").first().waitFor();
    await admin.getByRole("link", { name: "Admin management" }).click();
    await admin.getByRole("heading", { name: "Change administrator access" }).waitFor();
    const privilegeForm = admin.locator("form").filter({ has: admin.getByRole("heading", { name: "Change administrator access" }) });
    await privilegeForm.getByLabel("Account ID").fill(userId);
    await privilegeForm.getByLabel("Reason").fill("Browser privilege test");
    await privilegeForm.getByLabel("Your administrator password").fill(password);
    admin.once("dialog", (dialog) => dialog.accept());
    await privilegeForm.getByRole("button", { name: "Apply change" }).click();
    await admin.getByText(/browser_user.*active/).waitFor();
    assert.equal((await chat()).status(), 401);
    const promoted = await user.request.post("http://127.0.0.1:8002/api/v1/admin/auth/login", { data: { email, password } });
    assert.equal(promoted.status(), 200);
    const promotedToken = (await promoted.json()).access_token;
    await privilegeForm.getByLabel("Account ID").fill(userId);
    await privilegeForm.getByLabel("Action").selectOption("revoke");
    await privilegeForm.getByLabel("Reason").fill("Browser privilege test");
    await privilegeForm.getByLabel("Your administrator password").fill(password);
    admin.once("dialog", (dialog) => dialog.accept());
    await privilegeForm.getByRole("button", { name: "Apply change" }).click();
    await admin.getByText(/browser_user.*active/).waitFor({ state: "detached" });
    assert.equal((await user.request.get("http://127.0.0.1:8002/api/v1/admin/auth/me", { headers: { Authorization: `Bearer ${promotedToken}` } })).status(), 401);
    const createForm = admin.locator("form").filter({ has: admin.getByRole("heading", { name: "Create administrator" }) });
    await createForm.getByLabel("Username").fill("browser_second_admin");
    await createForm.getByLabel("Email").fill("browser-second-admin@example.com");
    await createForm.getByLabel("Reason").fill("Browser setup test");
    await createForm.getByLabel("Your administrator password").fill(password);
    admin.once("dialog", (dialog) => dialog.accept());
    await createForm.getByRole("button", { name: "Create setup token" }).click();
    const setupCard = admin.locator("section").filter({ has: admin.getByRole("heading", { name: "One-time setup token" }) });
    await setupCard.waitFor();
    const setupToken = await setupCard.locator("code").innerText();
    await setupCard.getByRole("button", { name: "Dismiss" }).click();
    const newAdmin = await userContext.newPage();
    await newAdmin.goto(`${base}/admin/setup`);
    await newAdmin.getByLabel("Setup token").fill(setupToken);
    await newAdmin.getByLabel("New password").fill(password);
    await newAdmin.getByRole("button", { name: "Set password" }).click();
    await newAdmin.getByLabel("Email").fill("browser-second-admin@example.com");
    await newAdmin.getByLabel("Password").fill(password);
    await newAdmin.getByRole("button", { name: "Sign in" }).click();
    await newAdmin.getByRole("heading", { name: "Overview" }).waitFor();
    const status = await user.request.get("http://127.0.0.1:8002/health");
    assert.equal(status.status(), 200);
    if (process.env.BROWSER_TEST_SCREENSHOT) await admin.screenshot({ path: process.env.BROWSER_TEST_SCREENSHOT, fullPage: true });
    console.log("PASS: real browser registration, approval, streaming, quota and model checks, alerts, admin promotion/demotion and one-time admin setup.");
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
