"use strict";

function enableRoundPlayback() {
  if (!document.documentElement) return false;
  document.documentElement.dataset.miguRoundPlayback = "1";
  return true;
}

if (!enableRoundPlayback()) {
  const observer = new MutationObserver(() => {
    if (enableRoundPlayback()) observer.disconnect();
  });
  observer.observe(document, { childList: true });
}
