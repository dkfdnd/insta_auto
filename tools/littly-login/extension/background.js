const loginUrl = "https://app.litt.ly/login";

function hostErrorStatus(message) {
  if (/not found/i.test(message)) return "host_not_found";
  if (/forbidden|not allowed/i.test(message)) return "host_forbidden";
  if (/failed to start/i.test(message)) return "host_start_failed";
  if (/has exited/i.test(message)) return "host_exited";
  if (/communicating/i.test(message)) return "host_protocol_error";
  return "host_unavailable";
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (message?.action !== "takeQueuedLogin" || sender.id !== chrome.runtime.id ||
      sender.frameId !== 0 || sender.url !== loginUrl ||
      !sender.tab?.active ||
      sender.tab.incognito) return;

  chrome.runtime.sendNativeMessage("com.hotpost.littly_login", { action: "take" }, result => {
    if (chrome.runtime.lastError) reply({ status: hostErrorStatus(chrome.runtime.lastError.message) });
    else reply(result);
  });
  return true;
});
