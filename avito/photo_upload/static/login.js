(function () {
  "use strict";

  const LOGIN_MS = 8000;
  const grid = document.getElementById("store-grid");
  const storeInput = document.getElementById("store");
  const form = document.getElementById("login-form");
  const errorEl = document.getElementById("login-error");
  const passwordInput = document.getElementById("password");
  const loginInput = document.getElementById("login");
  const userPasswordInput = document.getElementById("user-password");
  const submitBtn = form
    ? form.querySelector('button[type="submit"]')
    : null;

  if (!form) return;

  if (grid && storeInput) {
    grid.querySelectorAll(".store-card").forEach(function (card) {
      card.addEventListener("click", function () {
        grid.querySelectorAll(".store-card").forEach(function (c) {
          c.classList.remove("selected");
        });
        card.classList.add("selected");
        storeInput.value = card.getAttribute("data-prefix") || "";
        if (loginInput) loginInput.value = "";
        errorEl.classList.add("hidden");
        if (passwordInput) passwordInput.focus();
      });
    });
  }

  if (loginInput) {
    loginInput.addEventListener("input", function () {
      if (loginInput.value.trim() && storeInput) {
        storeInput.value = "";
        if (grid) {
          grid.querySelectorAll(".store-card").forEach(function (c) {
            c.classList.remove("selected");
          });
        }
      }
    });
  }

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (form.dataset.busy === "1") return;
    errorEl.classList.add("hidden");

    const login = loginInput ? loginInput.value.trim() : "";
    const store = storeInput ? storeInput.value.trim() : "";
    let payload;

    if (login) {
      payload = {
        login: login,
        password: userPasswordInput ? userPasswordInput.value : "",
      };
    } else if (store) {
      payload = {
        store: store,
        password: passwordInput ? passwordInput.value : "",
      };
    } else {
      errorEl.textContent = "Выберите магазин или введите логин";
      errorEl.classList.remove("hidden");
      return;
    }

    form.dataset.busy = "1";
    if (submitBtn) submitBtn.disabled = true;

    const ctrl = new AbortController();
    const timer = window.setTimeout(function () {
      try {
        ctrl.abort();
      } catch (_e) {}
    }, LOGIN_MS);

    let response;
    try {
      response = await fetch("api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload),
        signal: ctrl.signal,
      });
    } catch (_err) {
      window.clearTimeout(timer);
      form.dataset.busy = "0";
      if (submitBtn) submitBtn.disabled = false;
      errorEl.textContent = "Сеть не отвечает. Попробуйте ещё раз через пару секунд";
      errorEl.classList.remove("hidden");
      return;
    }
    window.clearTimeout(timer);

    if (!response.ok) {
      form.dataset.busy = "0";
      if (submitBtn) submitBtn.disabled = false;
      errorEl.textContent = login
        ? "Неверный логин или пароль"
        : "Неверный пароль";
      errorEl.classList.remove("hidden");
      return;
    }

    const data = await response.json().catch(function () {
      return {};
    });
    if (data.redirect) {
      window.location.href = data.redirect;
    } else {
      window.location.reload();
    }
  });
})();
