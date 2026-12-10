const loginUrl = "https://app.litt.ly/login";

function report(status) {
  document.documentElement.dataset.hotpostLittlyLogin = status;
}

function findForm() {
  const email = document.querySelector('input[placeholder="이메일 입력"]');
  const password = document.querySelector('input[type="password"][placeholder="비밀번호 입력"]');
  const submit = document.querySelector("button#login-form__submit");
  return [email, password, submit].every(element => element?.getClientRects().length)
    ? { email, password, submit } : null;
}

async function waitForForm() {
  const deadline = Date.now() + 12000;
  do {
    const form = findForm();
    if (form) return form;
    await new Promise(resolve => setTimeout(resolve, 150));
  } while (Date.now() < deadline && location.href === loginUrl);
  return null;
}

async function waitForSubmit(username, secret) {
  const deadline = Date.now() + 3500;
  while (location.href === loginUrl && Date.now() < deadline) {
    const current = findForm();
    if (current && !current.submit.disabled &&
        current.email.value === username && current.password.value === secret) {
      return current.submit;
    }
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  return null;
}

async function submitQueuedLogin() {
  if (location.href !== loginUrl || window.top !== window) return;
  report("waiting_for_form");
  const form = await waitForForm();
  if (!form || location.href !== loginUrl) {
    report("form_unavailable");
    return;
  }
  const { email, password, submit } = form;

  const result = await chrome.runtime.sendMessage({ action: "takeQueuedLogin" });
  if (result?.status !== "ready") {
    const status = result?.status;
    report(["idle", "missing", "invalid", "error", "host_not_found", "host_forbidden",
      "host_start_failed", "host_exited", "host_protocol_error", "host_unavailable"].includes(status)
      ? status : "extension_unavailable");
    return;
  }
  if (location.href !== loginUrl ||
      ![email, password, submit].every(element => element.isConnected)) {
    report("form_changed");
    return;
  }

  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  for (const [input, value] of [[email, result.username], [password, result.password]]) {
    setValue.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // React can replace form controls or enable submit after the input events.
  const readySubmit = await waitForSubmit(result.username, result.password);
  if (readySubmit && location.href === loginUrl && readySubmit.isConnected && !readySubmit.disabled) {
    report("submitting");
    readySubmit.click();
  } else {
    report("submit_unavailable");
  }
}

// A request is single use. A failure requires a fresh, explicit queue command.
submitQueuedLogin().catch(() => report("extension_unavailable"));
