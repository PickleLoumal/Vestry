const $ = (id) => document.getElementById(id);
const names = {
  "strategist/unified-system-v1": ["unified-system-v1", "系统"],
  "insights/daily-v1": ["daily-v1", "Daily insight"],
  "insights/budget-v1": ["budget-v1", "Budget insight"],
};
let page = 1,
  overview = null,
  selected = null,
  selectedVersion = null,
  selectedRevision = null,
  loading = false,
  refreshQueued = false;
const date = (value) =>
  value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
const element = (tag, text, className) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (className) e.className = className;
  return e;
};
function error(e) {
  $("error").textContent = e.message ?? String(e);
  $("error").hidden = false;
}
async function api(path, { method = "GET", body } = {}) {
  const r = await fetch("/admin/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-Vestry-Admin": "1" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json();
  if (!r.ok) {
    if (r.status === 401) {
      $("login").hidden = false;
      $("dashboard").hidden = true;
      $("logout").hidden = true;
      $("refresh").hidden = true;
    }
    const messages = {
      release_changed: "发布版本已发生变化，请刷新并重新比较后再发布。",
      publication_unconfirmed:
        "标签操作可能已完成，但分发确认失败。请刷新查看实际版本后再操作。",
      invalid_credentials: "管理密钥无效。",
      directory_sync_failed: "用户目录同步失败，当前显示上次成功的数据。",
      authentication_required: "请先登录。",
    };
    throw new Error(messages[d.error] ?? `操作失败：${d.error ?? r.status}`);
  }
  return d;
}
function versionLines(items) {
  const box = element("div");
  for (const i of items ?? []) {
    const name = names[i.prompt_id]?.[1] ?? i.prompt_id;
    box.append(
      element(
        "div",
        `${name} · ${i.version === 0 ? "内置" : `v${i.version}`}`,
        "version-line",
      ),
    );
    if (i.at) box.append(element("small", `开始使用 ${date(i.at)}`));
  }
  if (!items?.length) box.append(element("small", "尚无模型使用记录"));
  return box;
}
function render(d) {
  overview = d;
  $("dashboard").hidden = false;
  $("login").hidden = true;
  $("refresh").hidden = false;
  $("logout").hidden = false;
  $("freshness").textContent =
    `更新于 ${new Date(d.now).toLocaleTimeString("zh-CN")}`;
  $("error").hidden = true;
  $("source").textContent =
    `分发状态：${d.source.last_error ? "上游读取失败，保留上次有效版本" : "正常"} · 用户目录：${d.directory.last_success ? date(d.directory.last_success) : "尚未同步"}${d.directory.last_error ? "（最近同步失败）" : ""}`;
  $("releases").replaceChildren();
  for (const p of d.release?.prompts ?? []) {
    const card = element("article", undefined, "release");
    card.append(element("span", names[p.prompt_id]?.[1] ?? p.prompt_id));
    card.append(element("span", `v${p.version}`, "number"));
    card.append(element("div", names[p.prompt_id]?.[0] ?? p.prompt_id, "hash"));
    const b = element("button", "查看版本 / 发布 / 回滚");
    b.onclick = () => showVersions(p).catch(error);
    card.append(b);
    $("releases").append(card);
  }
  $("stats").replaceChildren();
  for (const [key, label] of [
    ["users", "账号"],
    ["devices", "已识别设备"],
    ["current", "已更新设备"],
    ["pending", "待更新设备"],
    ["failed", "同步失败"],
    ["unreported", "未上报账号"],
  ]) {
    const item = element("div", undefined, "stat");
    item.append(
      element("strong", String(d.summary[key])),
      element("span", label),
    );
    $("stats").append(item);
  }
  $("devices").replaceChildren();
  for (const row of d.rows) {
    const tr = element("tr");
    const user = element("td");
    user.append(
      element("strong", row.email ?? row.name ?? row.user_id),
      element("small", row.user_id),
      element("div", row.device_name ?? "尚无设备回执"),
    );
    if (row.device_id)
      user.append(element("small", `${row.app_version} · ${row.device_id}`));
    tr.append(user);
    const status = element("td");
    const labels = {
      current: "已更新",
      pending: "待更新",
      failed: "同步失败",
      unreported: "未上报",
    };
    status.append(
      element("span", labels[row.sync_state], "badge " + row.sync_state),
    );
    if (row.device_id)
      status.append(
        element("small", row.online ? "最近活跃" : "超过十五分钟未活跃"),
      );
    if (row.sync_error) status.append(element("small", row.sync_error));
    tr.append(status);
    const installed = element("td");
    installed.append(
      row.installed
        ? versionLines(row.installed)
        : element("small", "版本未知"),
    );
    tr.append(installed);
    const used = element("td");
    used.append(versionLines(row.used));
    tr.append(used);
    const times = element("td");
    times.append(
      element("div", date(row.installed_at)),
      element("small", `最近回执 ${date(row.last_seen)}`),
    );
    tr.append(times);
    const actions = element("td");
    if (row.device_id) {
      const b = element("button", "历史");
      b.onclick = () => showHistory(row).catch(error);
      actions.append(b);
    }
    tr.append(actions);
    $("devices").append(tr);
  }
  $("empty").hidden = d.rows.length !== 0;
  $("count").textContent = `${d.total} 条记录`;
  $("page").textContent =
    `第 ${page} / ${Math.max(1, Math.ceil(d.total / d.limit))} 页`;
  $("previous").disabled = page <= 1;
  $("next").disabled = page * d.limit >= d.total;
}
async function refresh() {
  if (loading) { refreshQueued = true; return; }
  loading = true;
  try {
    const data = await api(
      `overview?page=${page}&q=${encodeURIComponent($("search").value)}&state=${$("filter").value}`
    );
    if (!refreshQueued) render(data);
  } catch (e) {
    error(e);
  } finally {
    loading = false;
    if (refreshQueued) { refreshQueued = false; void refresh(); }
  }
}
async function showVersions(p) {
  selected = p;
  selectedRevision = overview.revision;
  selectedVersion = null;
  $("version-title").textContent = `${names[p.prompt_id][1]} · 版本管理`;
  $("current-text").textContent = p.text;
  $("edit-link").href =
    "https://us.cloud.langfuse.com/project/cmiwqlj8i00dtad075f6kxbq4/prompts";
  const data = await api("versions?name=" + names[p.prompt_id][0]);
  if (selected !== p) return;
  $("version-select").replaceChildren(
    ...data.versions
      .slice()
      .sort((a, b) => b - a)
      .map((v) => {
        const o = element(
          "option",
          `v${v}${v === p.version ? " · production" : ""}`,
        );
        o.value = v;
        return o;
      }),
  );
  $("version-select").value = String(p.version);
  $("version-dialog").showModal();
  await loadVersion();
}
async function loadVersion() {
  const version = Number($("version-select").value);
  $("publish").disabled = true;
  const p = await api(
    `version?name=${names[selected.prompt_id][0]}&version=${version}`,
  );
  if (
    !selected ||
    names[selected.prompt_id][0] !== p.name ||
    Number($("version-select").value) !== p.version
  )
    return;
  selectedVersion = p;
  $("version-text").textContent = p.prompt;
  $("version-info").textContent =
    `标签：${p.labels.join("、") || "无"} · ${p.commitMessage ?? "无版本说明"}`;
  $("publish").disabled = p.version === selected.version;
  $("publish").textContent =
    p.version < selected.version ? "回滚到所选版本" : "发布所选版本";
}
$("version-select").onchange = () => loadVersion().catch(error);
$("publish").onclick = async () => {
  if (!selectedVersion) return;
  const action = selectedVersion.version < selected.version ? "回滚" : "发布";
  if (
    !confirm(
      `确认${action} ${names[selected.prompt_id][0]} 到 v${selectedVersion.version}？在线设备会随后更新。`,
    )
  )
    return;
  $("publish").disabled = true;
  try {
    await api("publish", {
      method: "POST",
      body: {
        name: names[selected.prompt_id][0],
        version: selectedVersion.version,
        expected_revision: selectedRevision,
      },
    });
    $("version-dialog").close();
    await refresh();
    await audit();
  } catch (e) {
    error(e);
    $("version-dialog").close();
  }
};
async function showHistory(row) {
  const rows = await api(
    `history?user=${encodeURIComponent(row.user_id)}&device=${row.device_id}`,
  );
  $("history").replaceChildren();
  for (const r of rows) {
    const line = element("article", undefined, "history-row");
    line.append(
      element("strong", `${date(r.received_at)} · 回执 ${r.seq}`),
      versionLines(r.payload.installed),
      element("div", `同步错误：${r.payload.sync_error ?? "无"}`),
    );
    $("history").append(line);
  }
  if (!rows.length) $("history").append(element("p", "尚无历史记录"));
  $("history-dialog").showModal();
}
async function audit() {
  const rows = await api("audit");
  $("audit").replaceChildren(
    ...rows.map((r) =>
      element("p", `${date(r.at)} · ${r.outcome} · ${r.detail}`, "audit-row"),
    ),
  );
}
$("login-form").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api("login", { method: "POST", body: { token: $("token").value } });
    $("token").value = "";
    await refresh();
  } catch (e) {
    error(e);
  }
};
$("logout").onclick = async () => {
  try {
    await api("logout", { method: "POST" });
    location.reload();
  } catch (e) {
    error(e);
  }
};
$("refresh").onclick = refresh;
$("directory").onclick = async () => {
  const b = $("directory");
  b.disabled = true;
  b.textContent = "同步中…";
  try {
    await api("directory", { method: "POST" });
    await refresh();
  } catch (e) {
    error(e);
  } finally {
    b.disabled = false;
    b.textContent = "同步用户目录";
  }
};
$("previous").onclick = () => {
  page--;
  void refresh();
};
$("next").onclick = () => {
  page++;
  void refresh();
};
$("filter").onchange = () => {
  page = 1;
  void refresh();
};
let searchTimer;
$("search").oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    page = 1;
    void refresh();
  }, 250);
};
$("audit-section").ontoggle = () => {
  if ($("audit-section").open) void audit().catch(error);
};
setInterval(() => {
  if (!$("dashboard").hidden && !document.hidden && !$("version-dialog").open)
    void refresh();
}, 30000);
void refresh();
