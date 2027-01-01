// Memory Recorder popup: grab the active tab's readable text and ask the
// background service worker to POST it to the memory server.

const statusEl = document.getElementById("status");
const keyInput = document.getElementById("key");
const saveButton = document.getElementById("save");

function setStatus(text, kind) {
  statusEl.textContent = text;
  statusEl.className = kind || "";
}

async function getPageText(tabId) {
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId },
    func: () => (document.body ? document.body.innerText : ""),
  });
  return result || "";
}

saveButton.addEventListener("click", async () => {
  saveButton.disabled = true;
  setStatus("Saving…");
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.id) {
      throw new Error("No active tab found.");
    }

    const text = await getPageText(tab.id);
    if (!text.trim()) {
      throw new Error("No readable text found on this page.");
    }

    const host = tab.url ? new URL(tab.url).hostname : "page";
    const key = keyInput.value.trim() || `${host}-${Date.now()}`;

    const value = {
      text,
      url: tab.url || "",
      title: tab.title || "",
      recordedAt: new Date().toISOString(),
      source: "memory-recorder-extension",
    };

    chrome.runtime.sendMessage({ type: "SAVE_MEMORY", key, value }, (response) => {
      saveButton.disabled = false;
      if (chrome.runtime.lastError) {
        setStatus(chrome.runtime.lastError.message, "error");
      } else if (response && response.ok) {
        setStatus(`Saved under key "${key}".`, "ok");
      } else {
        setStatus(
          (response && response.error) ||
            "Could not reach the memory server. Is it running on 127.0.0.1:5000?",
          "error"
        );
      }
    });
  } catch (error) {
    saveButton.disabled = false;
    setStatus(error.message, "error");
  }
});
