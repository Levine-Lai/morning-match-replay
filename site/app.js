"use strict";

const snapshot = window.matchSnapshot;
const featured = document.querySelector("#featured");
const matchList = document.querySelector("#matches");
const status = document.querySelector("#status");
const filter = document.querySelector("#teams");
const rounds = document.querySelector("#round");
const controls = document.querySelector("#filters");
const roundPlayback = document.querySelector("#round-playback");
const playRound = document.querySelector("#play-round");
const playbackStatus = document.querySelector("#round-playback-status");
const actionsTemplate = document.querySelector("#action-template");
const teamTemplate = document.querySelector("#team-template");
const beijing = { timeZone: "Asia/Shanghai" };
const shortDate = new Intl.DateTimeFormat("zh-CN", { ...beijing, month: "long", day: "numeric" });
const clock = new Intl.DateTimeFormat("zh-CN", { ...beijing, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const updateTime = new Intl.DateTimeFormat("zh-CN", { ...beijing, month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const kickoffOptions = { ...beijing, month: "long", day: "numeric", weekday: "short" };
const aliases = {
  "托特纳姆热刺": "热刺 Tottenham Spurs",
  "曼城": "曼彻斯特城 Manchester City",
  "曼联": "曼彻斯特联 Manchester United",
  "利物浦": "Liverpool",
  "阿森纳": "枪手 Arsenal",
  "布伦特福德": "Brentford",
  "纽卡斯尔联": "纽卡 Newcastle",
  "利兹联": "Leeds",
  "富勒姆": "Fulham",
  "伯恩茅斯": "Bournemouth",
  "考文垂": "Coventry",
  "赫尔城": "Hull",
};

function node(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  if (text) element.textContent = text;
  return element;
}

function teamBadge(team) {
  const badge = teamTemplate.content.firstElementChild.cloneNode(true);
  const image = badge.querySelector("img");
  badge.querySelector("span").textContent = team.name;
  const hideBadge = () => {
    image.hidden = true;
    badge.classList.add("no-badge");
  };
  if (team.crest) {
    image.addEventListener("error", hideBadge, { once: true });
    image.src = team.crest;
  } else {
    hideBadge();
  }
  return badge;
}

function miguLink(match, video) {
  const url = new URL(`/p/live/${match.id}`, "https://www.miguvideo.com");
  url.searchParams.set("cid", video.id);
  return url;
}

function actions(match) {
  const group = actionsTemplate.content.firstElementChild.cloneNode(true);
  for (const [kind, video] of Object.entries({ replay: match.replay, highlights: match.highlights })) {
    const button = group.querySelector(`.action-${kind}`);
    if (!video) {
      button.remove();
      continue;
    }
    button.href = miguLink(match, video);
    button.target = "_blank";
    button.rel = "noopener noreferrer";
    const label = `${match.home.name} 对 ${match.away.name} ${button.textContent.trim()}`;
    button.setAttribute("aria-label", `${label}，在新标签页打开咪咕`);
    if (video.duration) button.title = `${video.duration} · 咪咕视频`;
  }
  const missing = match.replay ? (match.highlights ? "" : "集锦暂未找到") : (match.highlights ? "回放暂未找到" : "暂无回放或集锦");
  if (missing) {
    const note = group.querySelector(".pending");
    note.textContent = missing;
    note.hidden = false;
  }
  return group;
}

function hero(match) {
  const article = node("article", "hero");
  const copy = node("div", "hero-copy");
  const date = new Date(match.kickoff);
  const time = node("time", "hero-time", `${shortDate.format(date)} · ${clock.format(date)}`);
  time.dateTime = match.kickoff;
  const title = node("h2", "hero-title");
  title.append(node("span", "", match.home.name), node("span", "versus", "vs"), node("span", "", match.away.name));
  copy.append(time, title, actions(match));
  const pitch = node("div", "pitch");
  pitch.setAttribute("aria-hidden", "true");
  pitch.append(teamBadge(match.home), node("span", "versus", "vs"), teamBadge(match.away));
  article.append(copy, pitch);
  return article;
}

function fixture(match) {
  const line = node("li", "game-row");
  const kickoff = node("time", "kickoff", clock.format(new Date(match.kickoff)));
  kickoff.dateTime = match.kickoff;
  const pairing = node("div", "pairing");
  pairing.append(teamBadge(match.home), node("span", "versus", "vs"), teamBadge(match.away));
  line.append(kickoff, pairing);
  if (hasFinished(match)) line.append(actions(match));
  return line;
}

function dateGroups(matches) {
  const fragment = document.createDocumentFragment();
  const format = new Intl.DateTimeFormat("zh-CN", kickoffOptions);
  const days = new Map();
  for (const match of matches) {
    const date = match.kickoff.slice(0, 10);
    if (!days.has(date)) days.set(date, []);
    days.get(date).push(match);
  }
  for (const games of days.values()) {
    const group = node("div", "date-group");
    const title = node("h3", "date-title", format.format(new Date(games[0].kickoff)));
    const list = node("ul", "game-list");
    list.append(...games.map(fixture));
    group.append(title, list);
    fragment.append(group);
  }
  return fragment;
}

function searchable(match) {
  return [match.home.name, match.away.name, aliases[match.home.name], aliases[match.away.name]].join(" ").toLowerCase();
}

function roundKey(match) {
  return `${match.season}-${match.round}`;
}

function hasFinished(match) {
  return match.completed !== false;
}

function buildRoundQueue(matches) {
  if (matches.length !== 10) return [];
  const clips = matches.map(match => {
    const video = match.highlights;
    if (!hasFinished(match) || !video || !/^\d{1,2}:\d{2}$/.test(video.duration)) return null;
    const [minutes, seconds] = video.duration.split(":").map(Number);
    return { match, video, duration: minutes * 60 + seconds };
  });
  if (clips.some(clip => !clip || clip.duration < 30 || clip.duration > 3600)) return [];
  return clips.sort((first, second) =>
    first.match.kickoff.localeCompare(second.match.kickoff) || first.match.id.localeCompare(second.match.id));
}

function openRound(queue) {
  if (document.documentElement.dataset.miguRoundPlayback !== "1") {
    playbackStatus.textContent = "请在已启用最新版「咪咕比赛页防剧透」的 Edge 中打开。";
    return;
  }
  const url = miguLink(queue[0].match, queue[0].video);
  const clips = queue.map(({ match, video, duration }) => `${match.id}.${video.id}.${duration}`);
  url.hash = new URLSearchParams({ morningRound: clips.join(","), position: "0" });
  window.open(url, "_blank", "noopener,noreferrer");
}

function upcomingSection(matches, collapsed) {
  const ordered = [...matches].reverse();
  if (collapsed) {
    const details = node("details", "fixtures upcoming");
    details.append(node("summary", "upcoming-title", `待完赛 · ${matches.length} 场`), dateGroups(ordered));
    return details;
  }
  const section = node("section", "fixtures upcoming");
  section.append(node("h2", "section-title", "本轮赛程"), dateGroups(ordered));
  return section;
}

function show(matches) {
  const query = filter.value.trim().toLowerCase();
  const selectedRound = matches.filter(match => roundKey(match) === rounds.value);
  const queue = buildRoundQueue(selectedRound);
  roundPlayback.hidden = !queue.length;
  playbackStatus.textContent = "";
  playRound.onclick = queue.length ? () => openRound(queue) : null;
  const filtered = selectedRound.filter(match => searchable(match).includes(query));
  const finished = filtered.filter(hasFinished);
  const upcoming = filtered.filter(match => !hasFinished(match));
  const spotlight = query ? null : finished.shift();
  featured.replaceChildren(...(spotlight ? [hero(spotlight)] : []));
  matchList.replaceChildren();
  status.hidden = Boolean(filtered.length);
  status.textContent = status.hidden ? "" : (query ? "没有找到符合条件的比赛。" : "本轮暂无赛程。");
  if (finished.length) {
    const section = node("section", "fixtures");
    section.append(node("h2", "section-title", query ? "搜索结果" : "本轮其他比赛"), dateGroups(finished));
    matchList.append(section);
  }
  if (upcoming.length) matchList.append(upcomingSection(upcoming, Boolean(spotlight || finished.length) && !query));
}

function initialize() {
  if (!snapshot || !Array.isArray(snapshot.matches)) {
    status.textContent = "暂时无法加载比赛，请刷新页面重试。";
    status.hidden = false;
    return;
  }
  document.querySelector("#updated").textContent = `数据更新 ${updateTime.format(new Date(snapshot.updatedAt))}`;
  if (!snapshot.matches.length) {
    status.textContent = "近期暂无已经结束的比赛。";
    status.hidden = false;
    return;
  }
  const seasons = [...new Set(snapshot.matches.map(match => match.season))].sort().reverse();
  for (const season of seasons) {
    const group = document.createElement("optgroup");
    group.label = `${season} 赛季`;
    for (let round = 1; round <= 38; round++) {
      group.append(new Option(`第 ${round} 轮`, roundKey({ season, round })));
    }
    rounds.append(group);
  }
  const latest = snapshot.matches.find(hasFinished) || snapshot.matches.at(-1);
  rounds.value = roundKey(latest);
  controls.hidden = false;
  const render = () => show(snapshot.matches);
  filter.addEventListener("input", render);
  rounds.addEventListener("change", render);
  render();
}

initialize();
