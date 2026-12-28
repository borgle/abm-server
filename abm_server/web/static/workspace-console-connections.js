import { formatTime, request } from "./api.js";
import { confirmAction, escapeHtml, openModal, closeModal, toast } from "./ui.js";
import { t } from "./workspace-i18n.js";

const $ = (id) => document.getElementById(id);
const state = { keys: [], connections: [], agents: [], agent: "claude" };

function keyRow(key) {
  const online = state.connections.find((item) => item.id === key.id)?.online;
  const status =
    key.status === "revoked"
      ? `<span class="ws-status ws-status-bad">${escapeHtml(t("workspace.revoked"))}</span>`
      : online
        ? `<span class="ws-status ws-status-ok">${escapeHtml(t("workspace.connected"))}</span>`
        : `<span class="ws-status ws-status-warn">${escapeHtml(t("workspace.offline"))}</span>`;
  return `
    <tr>
      <td><b>${escapeHtml(key.name)}</b></td>
      <td>${status}</td>
      <td class="ws-key-prefix">${escapeHtml(key.prefix)}</td>
      <td>${key.lastUsedAt ? escapeHtml(formatTime(key.lastUsedAt)) : escapeHtml(t("workspace.never"))}</td>
      <td class="ws-actions-cell">
        <button class="ws-btn ws-btn-small" type="button" data-copy="${escapeHtml(key.prefix)}">${escapeHtml(t("workspace.copy"))}</button>
        ${key.status === "active" ? `<button class="ws-btn ws-btn-small ws-btn-danger" type="button" data-revoke="${key.id}">${escapeHtml(t("workspace.revoke"))}</button>` : ""}
      </td>
    </tr>`;
}

function renderKeys() {
  const active = state.keys.filter((key) => key.status === "active").length;
  $("wsKeySummary").textContent = t("workspace.keysSummary", { active, total: state.keys.length });
  const online = state.keys.some((key) => state.connections.find((item) => item.id === key.id)?.online);
  $("wsKeyOnlineStatus").textContent = online ? t("workspace.connected") : t("workspace.offline");
  $("wsKeyOnlineStatus").className = `ws-status ${online ? "ws-status-ok" : "ws-status-warn"}`;
  const body = $("wsKeysBody");
  if (!state.keys.length) {
    body.innerHTML = `<tr><td colspan="5"><div class="ws-empty">${escapeHtml(t("workspace.noKeys"))}</div></td></tr>`;
    return;
  }
  body.innerHTML = state.keys.map(keyRow).join("");
  body.querySelectorAll("[data-revoke]").forEach((button) => {
    button.addEventListener("click", () => revokeKey(button.dataset.revoke));
  });
  body.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", () => {
      navigator.clipboard?.writeText(button.dataset.copy).catch(() => {});
      toast(t("workspace.copied"));
    });
  });
}

function renderExtension() {
  const online = state.connections.filter((item) => item.online).length;
  $("wsExtensionBadge").textContent = online ? t("workspace.connected") : t("workspace.offline");
  $("wsExtensionBadge").className = `ws-status ${online ? "ws-status-ok" : "ws-status-warn"}`;
  const list = $("wsExtensionList");
  if (!state.connections.length) {
    list.innerHTML = `<div class="ws-empty">${escapeHtml(t("workspace.noExtension"))}</div>`;
    return;
  }
  list.innerHTML = state.connections
    .map(
      (item) => `<div class="ws-list-row">
        <span class="ws-dot ${item.online ? "ws-dot-on" : ""}"></span>
        <span><b>${escapeHtml(item.name)}</b><small>${escapeHtml(item.online ? t("workspace.connected") : t("workspace.offline"))}${item.extensionVersion ? " · v" + escapeHtml(item.extensionVersion) : ""}</small></span>
        <span class="right"><span class="ws-pill">${escapeHtml(item.prefix)}</span></span>
      </div>`,
    )
    .join("");
}

function agentCode(client) {
  const endpoint = `${window.location.origin.replace(/\/+$/, "")}/mcp`;
  if (client === "claude") return `claude mcp add --transport http abm ${endpoint}`;
  if (client === "codex") return `codex mcp add abm --url ${endpoint}\ncodex mcp login abm`;
  if (client === "cursor")
    return JSON.stringify({ mcpServers: { abm: { url: endpoint } } }, null, 2);
  return JSON.stringify({ mcpServers: { abm: { type: "http", url: endpoint } } }, null, 2);
}

function renderAgent() {
  $("wsAgentCode").textContent = agentCode(state.agent);
  document.querySelectorAll("#wsAgentTabs button").forEach((button) => {
    button.classList.toggle("on", button.dataset.agent === state.agent);
  });
}

async function load() {
  try {
    const [keys, extension, agents] = await Promise.all([
      request("/api/v1/api-keys"),
      request("/api/v1/extension/status"),
      request("/api/v1/mcp-agents"),
    ]);
    state.keys = keys || [];
    state.connections = extension.connections || [];
    state.agents = agents || [];
    renderKeys();
    renderExtension();
    renderAgents();
  } catch {
    toast(t("workspace.loadFailed"), true);
  }
}

function agentStatusLabel(status) {
  if (status === "revoked") return t("workspace.agentStatusRevoked");
  if (status === "expired") return t("workspace.agentStatusExpired");
  return t("workspace.agentStatusActive");
}

function agentBindingHtml(agent) {
  if (agent.connectionMode === "all") {
    return `<span class="ws-pill">${escapeHtml(t("workspace.agentAllKeys"))}</span>`;
  }
  const keys = agent.connectionKeys || [];
  if (!keys.length) return escapeHtml(t("workspace.agentNoKeys"));
  return keys
    .map((key) => {
      const suffix = key.status === "revoked" ? ` (${escapeHtml(t("workspace.revoked"))})` : "";
      return `${escapeHtml(key.name)} · ${escapeHtml(key.prefix)}${suffix}`;
    })
    .join("<br>");
}

function renderAgents() {
  const body = $("wsAgentsBody");
  if (!state.agents.length) {
    body.innerHTML = `<tr><td colspan="6"><div class="ws-empty">${escapeHtml(t("workspace.agentEmpty"))}</div></td></tr>`;
    return;
  }
  body.innerHTML = state.agents
    .map((agent) => {
      const active = agent.status === "active";
      const statusClass = active
        ? "ws-status-ok"
        : agent.status === "revoked"
          ? "ws-status-bad"
          : "ws-status-warn";
      const actions = active
        ? `<button class="ws-btn ws-btn-small" type="button" data-edit-agent="${escapeHtml(agent.id)}">${escapeHtml(t("workspace.agentEdit"))}</button>
           <button class="ws-btn ws-btn-small ws-btn-danger" type="button" data-revoke-agent="${escapeHtml(agent.id)}">${escapeHtml(t("workspace.revoke"))}</button>`
        : `<button class="ws-btn ws-btn-small ws-btn-danger" type="button" data-delete-agent="${escapeHtml(agent.id)}">${escapeHtml(t("workspace.delete"))}</button>`;
      return `<tr>
        <td><b>${escapeHtml(agent.name)}</b></td>
        <td>${escapeHtml(agent.clientName || "—")}</td>
        <td>${agentBindingHtml(agent)}</td>
        <td>${agent.lastUsedAt ? escapeHtml(formatTime(agent.lastUsedAt)) : escapeHtml(t("workspace.never"))}</td>
        <td><span class="ws-status ${statusClass}">${escapeHtml(agentStatusLabel(agent.status))}</span></td>
        <td class="ws-actions-cell">${actions}</td>
      </tr>`;
    })
    .join("");
  body.querySelectorAll("[data-edit-agent]").forEach((button) => {
    button.addEventListener("click", () => openAgentEditor(button.dataset.editAgent));
  });
  body.querySelectorAll("[data-revoke-agent]").forEach((button) => {
    button.addEventListener("click", () => revokeAgent(button.dataset.revokeAgent));
  });
  body.querySelectorAll("[data-delete-agent]").forEach((button) => {
    button.addEventListener("click", () => deleteAgent(button.dataset.deleteAgent));
  });
}

function openAgentEditor(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  if (!agent) return;
  const keys = state.keys.filter((key) => key.status === "active");
  const selected = new Set(agent.connectionIds || []);
  const onlineIds = new Set(
    state.connections.filter((item) => item.online).map((item) => item.id),
  );
  const options =
    keys
      .map(
        (key) => `<label class="consent-choice">
          <input type="checkbox" name="wsAgentKey" value="${escapeHtml(key.id)}" ${selected.has(key.id) ? "checked" : ""}>
          <span>${escapeHtml(key.name)} · ${escapeHtml(key.prefix)} · ${escapeHtml(onlineIds.has(key.id) ? t("workspace.connected") : t("workspace.offline"))}</span>
        </label>`,
      )
      .join("") || `<p class="muted small">${escapeHtml(t("workspace.noKeys"))}</p>`;
  const modal = openModal(
    `<div class="ws-modal-content">
      <h2>${escapeHtml(t("workspace.agentEditTitle"))}</h2>
      <label class="ws-field">${escapeHtml(t("workspace.agentNameLabel"))}<input class="ws-input" id="wsAgentName" value="${escapeHtml(agent.name)}" maxlength="120"></label>
      <div class="ws-field"><span>${escapeHtml(t("workspace.agentBindingLabel"))}</span>
        <label class="consent-choice"><input type="radio" name="wsAgentMode" value="all" ${agent.connectionMode === "all" ? "checked" : ""}><span>${escapeHtml(t("workspace.agentBindingAll"))}</span></label>
        <label class="consent-choice"><input type="radio" name="wsAgentMode" value="selected" ${agent.connectionMode === "selected" ? "checked" : ""}><span>${escapeHtml(t("workspace.agentBindingSelected"))}</span></label>
        <div id="wsAgentKeys" class="consent-options" ${agent.connectionMode === "selected" ? "" : "hidden"}>${options}</div>
        <p class="ws-hint">${escapeHtml(t("workspace.agentImmediateHint"))}</p>
      </div>
      <div class="ws-actions" style="justify-content:flex-end;margin-top:14px">
        <button class="ws-btn" type="button" data-modal-action="cancel">${escapeHtml(t("workspace.cancel"))}</button>
        <button class="ws-btn ws-btn-primary" type="button" id="wsAgentSave">${escapeHtml(t("workspace.agentSave"))}</button>
      </div>
    </div>`,
    t("workspace.agentEditTitle"),
  );
  const syncMode = () => {
    const mode = modal.querySelector('input[name="wsAgentMode"]:checked')?.value || "all";
    $("wsAgentKeys").hidden = mode !== "selected";
  };
  modal.querySelectorAll('input[name="wsAgentMode"]').forEach((input) => {
    input.addEventListener("change", syncMode);
  });
  modal.onclick = (event) => {
    if (event.target.closest('[data-modal-action="cancel"]')) closeModal();
  };
  $("wsAgentSave").addEventListener("click", async () => {
    const name = $("wsAgentName").value.trim();
    if (!name) return toast(t("workspace.agentNameRequired"), true);
    const mode = modal.querySelector('input[name="wsAgentMode"]:checked')?.value || "all";
    const connectionIds =
      mode === "selected"
        ? Array.from(
            modal.querySelectorAll('input[name="wsAgentKey"]:checked'),
            (input) => input.value,
          )
        : [];
    try {
      await request(`/api/v1/mcp-agents/${encodeURIComponent(agent.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ name, connectionMode: mode, connectionIds }),
      });
      closeModal();
      toast(t("workspace.agentSaved"));
      await load();
    } catch (error) {
      toast(error?.message || t("workspace.agentEditFailed"), true);
    }
  });
}

function revokeAgent(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  confirmAction(
    t("workspace.agentRevokeTitle"),
    t("workspace.agentRevokeBody", { name: agent?.name || "" }),
    async () => {
      try {
        await request(`/api/v1/mcp-agents/${agentId}/revoke`, { method: "POST" });
        toast(t("workspace.agentRevoked"));
        await load();
      } catch (error) {
        toast(error?.message || t("workspace.agentRevokeFailed"), true);
      }
    },
  );
}

function deleteAgent(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  confirmAction(
    t("workspace.agentDeleteTitle"),
    t("workspace.agentDeleteBody", { name: agent?.name || "" }),
    async () => {
      try {
        await request(`/api/v1/mcp-agents/${agentId}`, { method: "DELETE" });
        toast(t("workspace.agentDeleted"));
        await load();
      } catch (error) {
        toast(error?.message || t("workspace.agentDeleteFailed"), true);
      }
    },
  );
}

function openCreateKey() {
  const modal = openModal(
    `<div class="ws-modal-content">
      <h2>${escapeHtml(t("workspace.createKey"))}</h2>
      <p>${escapeHtml(t("workspace.createKeyLead"))}</p>
      <label class="ws-field">${escapeHtml(t("workspace.keyName"))}<input class="ws-input" id="wsNewKeyName" placeholder="${escapeHtml(t("workspace.keyNamePlaceholder"))}" /></label>
      <div class="ws-actions" style="justify-content:flex-end;margin-top:14px">
        <button class="ws-btn" type="button" data-modal-action="cancel">${escapeHtml(t("workspace.cancel"))}</button>
        <button class="ws-btn ws-btn-primary" type="button" id="wsCreateKeyConfirm">${escapeHtml(t("workspace.create"))}</button>
      </div>
    </div>`,
    t("workspace.createKey"),
  );
  modal.onclick = (event) => {
    if (event.target.closest('[data-modal-action="cancel"]')) closeModal();
  };
  $("wsCreateKeyConfirm").addEventListener("click", async () => {
    const name = $("wsNewKeyName").value.trim();
    if (!name) return toast(t("workspace.keyNameRequired"), true);
    try {
      const result = await request("/api/v1/api-keys", {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      closeModal();
      showSecret(result);
      await load();
    } catch {
      toast(t("workspace.createKeyFailed"), true);
    }
  });
}

function showSecret(key) {
  const modal = openModal(
    `<div class="ws-modal-content">
      <h2>${escapeHtml(t("workspace.saveKey"))}</h2>
      <p>${escapeHtml(t("workspace.saveKeyLead"))}</p>
      <div class="ws-code">${escapeHtml(key.plaintext)}</div>
      <div class="ws-actions" style="justify-content:flex-end;margin-top:14px">
        <button class="ws-btn" type="button" id="wsCopySecret">${escapeHtml(t("workspace.copy"))}</button>
        <button class="ws-btn ws-btn-primary" type="button" data-modal-action="close">${escapeHtml(t("workspace.saved"))}</button>
      </div>
    </div>`,
    t("workspace.saveKey"),
  );
  modal.onclick = (event) => {
    if (event.target.closest('[data-modal-action="close"]')) closeModal();
  };
  $("wsCopySecret").addEventListener("click", () => {
    navigator.clipboard?.writeText(key.plaintext).catch(() => {});
    toast(t("workspace.copied"));
  });
}

function revokeKey(keyId) {
  const key = state.keys.find((item) => item.id === keyId);
  confirmAction(
    t("workspace.revokeKeyTitle"),
    t("workspace.revokeKeyBody", { name: key?.name || "" }),
    async () => {
      try {
        await request(`/api/v1/api-keys/${keyId}`, { method: "DELETE" });
        toast(t("workspace.keyRevoked"));
        await load();
      } catch {
        toast(t("workspace.revokeKeyFailed"), true);
      }
    },
  );
}

$("wsCreateKey").addEventListener("click", openCreateKey);
$("wsRefreshExtension").addEventListener("click", load);
$("wsAgentTabs").addEventListener("click", (event) => {
  const button = event.target.closest("[data-agent]");
  if (!button) return;
  state.agent = button.dataset.agent;
  renderAgent();
});
$("wsCopyAgent").addEventListener("click", () => {
  navigator.clipboard?.writeText(agentCode(state.agent)).catch(() => {});
  toast(t("workspace.copied"));
});

window.wsReady?.then((user) => {
  if (!user) return;
  load();
  renderAgent();
  window.addEventListener("workspace:language", () => {
    load();
    renderAgent();
  });
});
