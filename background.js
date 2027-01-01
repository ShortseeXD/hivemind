// Memory Recorder — background service worker (Manifest V3).
//
// The popup extracts the page text and hands it to this worker, which
// POSTs it to the local Memory Storage App API. Doing the fetch here
// (instead of in the popup) means the request still completes if the
// popup closes while it is in flight.

const MEMORY_API_BASE = "http://127.0.0.1:5000";

chrome.runtime.onInstalled.addListener(() => {
  console.log("[Memory Recorder] installed");
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "SAVE_MEMORY") {
    return false;
  }

  // Encode each path segment separately so keys like "chatgpt/session-1"
  // keep their slashes and match a plain GET /memory/chatgpt/session-1.
  const encodedKey = message.key.split("/").map(encodeURIComponent).join("/");

  fetch(`${MEMORY_API_BASE}/memory/${encodedKey}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(message.value),
  })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`Memory server responded with ${response.status}`);
      }
      sendResponse({ ok: true });
    })
    .catch((error) => {
      sendResponse({ ok: false, error: error.message });
    });

  return true; // keep the message channel open for the async response
});
