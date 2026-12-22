"use strict";

(() => {
  const currentUrl = new URL(location.href);
  const fragment = new URLSearchParams(currentUrl.hash.slice(1));
  const entries = fragment.get("morningRound")?.split(",") || [];
  const positionText = fragment.get("position");
  if (entries.length !== 10 || !/^[0-9]$/.test(positionText || "")) return;

  const clips = entries.map(entry => {
    const parts = /^(\d{1,20})\.(\d{1,20})\.(\d{2,4})$/.exec(entry);
    if (!parts) return null;
    const [, matchId, videoId, seconds] = parts;
    const duration = Number(seconds);
    return duration >= 30 && duration <= 3600 ? { matchId, videoId, duration } : null;
  });
  if (clips.some(clip => !clip) || new Set(clips.map(clip => clip.matchId)).size !== 10) return;

  const position = Number(positionText);
  const current = clips[position];
  if (currentUrl.pathname !== `/p/live/${current.matchId}` || currentUrl.searchParams.get("cid") !== current.videoId) return;
  function markPage() {
    if (!document.documentElement) return false;
    document.documentElement.dataset.miguRound = "1";
    return true;
  }
  if (!markPage()) {
    const observer = new MutationObserver(() => {
      if (markPage()) observer.disconnect();
    });
    observer.observe(document, { childList: true });
  }

  function showProgress(text) {
    const target = document.querySelector(".sport-live-page .right-tab");
    if (!target) return;
    let progress = document.getElementById("morning-round-progress");
    if (!progress) {
      progress = document.createElement("p");
      progress.id = "morning-round-progress";
      progress.setAttribute("role", "status");
      target.prepend(progress);
    }
    progress.textContent = text;
  }

  function playerVideo(event) {
    const video = event.target;
    return video instanceof HTMLVideoElement && video.closest("#sport-live") ? video : null;
  }

  let finished = false;
  document.addEventListener("playing", event => {
    const video = playerVideo(event);
    if (!video) return;
    video.dataset.roundPlaying = "";
    if (!finished && Math.abs(video.duration - current.duration) <= 3) {
      showProgress(`整轮集锦 ${position + 1} / ${clips.length}`);
    }
  }, true);

  document.addEventListener("emptied", event => {
    const video = playerVideo(event);
    if (video) delete video.dataset.roundPlaying;
  }, true);

  document.addEventListener("ended", event => {
    const video = playerVideo(event);
    if (
      finished || !video?.ended || !video.hasAttribute("data-round-playing")
      || !Number.isFinite(video.duration) || Math.abs(video.duration - current.duration) > 3
    ) return;

    finished = true;
    // Keep Migu within the chosen queue instead of following its follow-up suggestions.
    event.stopImmediatePropagation();
    const next = clips[position + 1];
    if (!next) {
      showProgress("整轮集锦已播完");
      return;
    }

    const nextUrl = new URL(`/p/live/${next.matchId}`, currentUrl.origin);
    nextUrl.searchParams.set("cid", next.videoId);
    fragment.set("position", String(position + 1));
    nextUrl.hash = fragment.toString();
    location.replace(nextUrl);
  }, true);
})();
