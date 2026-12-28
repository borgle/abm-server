import { accountError, initAccountPage, t } from "./account-i18n.js";
import { request, showNotice } from "./api.js";

const SCOPE_KEYS = {
  browser: "consent.scope.browser",
  "account:read": "consent.scope.accountRead",
  "account:write": "consent.scope.accountWrite",
};

function translateScopes() {
  document.querySelectorAll("[data-scope]").forEach((element) => {
    const key = SCOPE_KEYS[element.dataset.scope];
    if (key) {
      element.textContent = t(key);
    }
  });
}

initAccountPage({
  titleKey: "consent.pageTitle",
  onChange() {
    translateScopes();
  },
});

const form = document.getElementById("consent-form");

if (form) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const decision = event.submitter?.value === "deny" ? "deny" : "approve";
    const requestId = form.dataset.requestId;
    const buttons = form.querySelectorAll("button");
    buttons.forEach((button) => {
      button.disabled = true;
    });
    try {
      const result = await request("/oauth/authorize", {
        method: "POST",
        body: JSON.stringify({ requestId, decision }),
      });
      window.location.assign(result.redirect);
    } catch (error) {
      showNotice(accountError(error), true);
      buttons.forEach((button) => {
        button.disabled = false;
      });
    }
  });
}
