(function () {
  "use strict";

  const STATIC_VERSION = "13";
  const QUEUE_WATCH_MS = 12000;
  const NET = window.PHOTO_NET || {};
  let queueSettled = false;
  let activeStoreTab = "upload";
  let storeTabTimer = null;

  async function netFetch(key, url, options) {
    if (NET.isVisible && !NET.isVisible()) {
      throw new DOMException("page hidden", "AbortError");
    }
    if (NET.guardedFetch) {
      return NET.guardedFetch(key, url, options);
    }
    return fetch(url, options);
  }

  function isNetAbort(err) {
    return NET.isAbort ? NET.isAbort(err) : false;
  }

  function clientBeacon(event, extra) {
    const payload = {
      event: event,
      href: String(window.location.href || "").slice(0, 200),
      readyState: document.readyState,
      online: navigator.onLine !== false,
      t: Date.now(),
    };
    if (extra && typeof extra === "object") {
      if (extra.reason) payload.reason = String(extra.reason).slice(0, 120);
    }
    const body = JSON.stringify(payload);
    try {
      if (navigator.sendBeacon) {
        navigator.sendBeacon(
          "api/client-log",
          new Blob([body], { type: "application/json" })
        );
        return;
      }
    } catch (_err) {}
    try {
      fetch("api/client-log", {
        method: "POST",
        body: body,
        headers: { "Content-Type": "application/json" },
        keepalive: true,
      });
    } catch (_err2) {}
  }

  const articleInput = document.getElementById("article");
  const articleHint = document.getElementById("article-hint");
  const searchResults = document.getElementById("search-results");
  const pendingList = document.getElementById("pending-list");
  const pendingCount = document.getElementById("pending-count");
  const cameraFallback = document.getElementById("camera-fallback");
  const openCameraBtn = document.getElementById("open-camera");
  const nextShotHint = document.getElementById("next-shot-hint");
  const uploadBtn = document.getElementById("upload");
  const queueList = document.getElementById("queue-list");
  const refreshQueueBtn = document.getElementById("refresh-queue");
  const inStoreOnly = document.getElementById("in-store-only");
  const toast = document.getElementById("toast");
  const loadingEl = document.getElementById("loading");
  const loadingText = document.getElementById("loading-text");
  const cameraModal = document.getElementById("camera-modal");
  const cameraVideo = document.getElementById("camera-video");
  const cameraOverlay = document.getElementById("camera-overlay");
  const cameraTitle = document.getElementById("camera-title");
  const cameraHint = document.getElementById("camera-hint");
  const cameraExample = document.getElementById("camera-example");
  const cameraClose = document.getElementById("camera-close");
  const cameraCapture = document.getElementById("camera-capture");
  const cameraSystemBtn = document.getElementById("camera-system");
  const logoutBtn = document.getElementById("logout");
  const UPLOAD_LABEL = "Отправить на сервер";
  const KIND_STORAGE_KEY = "photo_upload_kind";

  if (!articleInput || !uploadBtn || !queueList || !refreshQueueBtn) {
    console.error("photo upload: missing required DOM nodes");
    clientBeacon("dom_missing");
    return;
  }

  /** @type {{id:string,index:number,filename:string,relativePath:string,blob:Blob,url:string}[]} */
  let pending = [];
  let lookupTimer = null;
  let searchTimer = null;
  let hintTimer = null;
  /** @type {MediaStream | null} */
  let cameraStream = null;
  let productKind = "tire";

  function showToast(message) {
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("show");
    window.setTimeout(function () {
      toast.classList.remove("show");
    }, 2800);
  }

  function setLoading(active, text) {
    if (!loadingEl) return;
    loadingEl.classList.toggle("hidden", !active);
    loadingEl.setAttribute("aria-busy", active ? "true" : "false");
    document.body.classList.toggle("is-loading", active);
    if (loadingText && text) {
      loadingText.textContent = text;
    }
  }

  function currentArticle() {
    return articleInput.value.trim();
  }

  function validArticle(article) {
    return /^\d{4,}$/.test(article);
  }

  function formatArticleLabel(article, star) {
    return star ? article + " *" : article;
  }

  function storePrefix() {
    const session = window.PHOTO_UPLOAD_SESSION || {};
    return session.prefix || "md";
  }

  function currentKind() {
    return productKind === "wheel" ? "wheel" : "tire";
  }

  function kindQuery() {
    return "kind=" + encodeURIComponent(currentKind());
  }

  function emptyArticleHint() {
    return currentKind() === "wheel"
      ? "Введите артикул диска"
      : "Введите артикул шины";
  }

  function clearPending() {
    for (let i = 0; i < pending.length; i += 1) {
      URL.revokeObjectURL(pending[i].url);
    }
    pending = [];
    renderPending();
  }

  function setProductKind(kind, refresh) {
    productKind = kind === "wheel" ? "wheel" : "tire";
    try {
      window.localStorage.setItem(KIND_STORAGE_KEY, productKind);
    } catch (_err) {
      /* ignore */
    }
    document.querySelectorAll(".kind-tab").forEach(function (tab) {
      const active = tab.getAttribute("data-kind") === productKind;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (articleHint && !currentArticle()) {
      articleHint.textContent = emptyArticleHint();
      articleHint.className = "hint";
    }
    if (refresh) {
      clearPending();
      lookupArticle();
      loadQueue();
      scheduleNextShotHint();
    }
  }

  function scheduleNextShotHint() {
    if (!nextShotHint) return;
    window.clearTimeout(hintTimer);
    hintTimer = window.setTimeout(updateNextShotHint, 200);
  }

  function renderPending() {
    if (pendingList) pendingList.innerHTML = "";
    if (pendingCount) pendingCount.textContent = String(pending.length);
    uploadBtn.disabled = pending.length === 0 || !currentArticle();
    uploadBtn.textContent = UPLOAD_LABEL;

    for (const item of pending) {
      const card = document.createElement("div");
      card.className = "pending-item";
      card.innerHTML =
        '<img alt="Превью" src="' +
        item.url +
        '"><div class="pending-meta"><strong>Фото ' +
        item.index +
        '</strong><code>' +
        item.relativePath +
        '</code><div class="pending-actions"><button type="button" class="btn btn-danger" data-id="' +
        item.id +
        '">Удалить</button></div></div>';
      pendingList.appendChild(card);
    }

    const removeButtons = pendingList.querySelectorAll("button[data-id]");
    for (let i = 0; i < removeButtons.length; i += 1) {
      removeButtons[i].addEventListener("click", function () {
        const id = removeButtons[i].getAttribute("data-id");
        const found = pending.find(function (item) {
          return item.id === id;
        });
        if (found) {
          URL.revokeObjectURL(found.url);
          pending = pending.filter(function (item) {
            return item.id !== id;
          });
          renderPending();
        }
      });
    }
    scheduleNextShotHint();
  }

  async function lookupArticle() {
    const article = currentArticle();
    if (!articleHint) return;
    if (!article) {
      articleHint.textContent = emptyArticleHint();
      articleHint.className = "hint";
      return;
    }
    try {
      const response = await fetch(
        "api/stock/lookup?article=" +
          encodeURIComponent(article) +
          "&" +
          kindQuery()
      );
      if (!response.ok) return;
      const data = await response.json();
      if (data.found) {
        articleHint.textContent =
          data.nomenclature + " · на складе: " + data.quantity;
        articleHint.className = "hint ok";
      } else {
        articleHint.textContent =
          "Артикул не найден в остатках — можно снять, но проверьте номер";
        articleHint.className = "hint warn";
      }
    } catch (_err) {
      /* ignore lookup errors */
    }
  }

  async function searchArticles() {
    if (!searchResults) return;
    const q = currentArticle();
    if (q.length < 2) {
      searchResults.classList.add("hidden");
      searchResults.innerHTML = "";
      return;
    }
    try {
      const response = await fetch(
        "api/stock/search?q=" + encodeURIComponent(q) + "&" + kindQuery()
      );
      if (!response.ok) return;
      const rows = await response.json();
      if (!rows.length) {
        searchResults.classList.add("hidden");
        searchResults.innerHTML = "";
        return;
      }
      searchResults.innerHTML = "";
      for (let i = 0; i < Math.min(rows.length, 8); i += 1) {
        const row = rows[i];
        const button = document.createElement("button");
        button.type = "button";
        button.className = "pick-item";
        button.innerHTML =
          "<strong>" +
          formatArticleLabel(row.article, row.star) +
          "</strong><span>" +
          row.nomenclature +
          "</span>";
        button.addEventListener("click", function () {
          articleInput.value = row.article;
          searchResults.classList.add("hidden");
          lookupArticle();
          renderPending();
        });
        searchResults.appendChild(button);
      }
      searchResults.classList.remove("hidden");
    } catch (_err) {
      /* ignore search errors */
    }
  }

  async function nextIndexForArticle(article) {
    const response = await fetch(
      "api/next-index?article=" +
        encodeURIComponent(article) +
        "&" +
        kindQuery()
    );
    if (!response.ok) {
      throw new Error("Не удалось получить номер фото");
    }
    return response.json();
  }

  async function resolveNextMeta(article) {
    const used = new Set(
      pending.map(function (item) {
        return item.index;
      })
    );
    let meta = await nextIndexForArticle(article);
    while (used.has(meta.index)) {
      meta.index += 1;
      meta.filename =
        meta.index === 1 ? article + ".jpg" : article + "-" + meta.index + ".jpg";
      meta.relative_path =
        (currentKind() === "wheel" ? "wheels/" : "") +
        storePrefix() +
        "/" +
        meta.filename;
    }
    return meta;
  }

  async function fetchShotGuide(index) {
    const response = await fetch(
      "api/shot-guide?index=" +
        encodeURIComponent(String(index)) +
        "&" +
        kindQuery()
    );
    if (!response.ok) {
      throw new Error("Не удалось загрузить подсказку кадра");
    }
    return response.json();
  }

  async function updateNextShotHint() {
    if (!nextShotHint) return;
    const article = currentArticle();
    if (!validArticle(article)) {
      nextShotHint.textContent = "Введите артикул — подскажем следующий кадр";
      return;
    }
    try {
      const meta = await resolveNextMeta(article);
      const guide = await fetchShotGuide(meta.index);
      nextShotHint.innerHTML =
        "Следующий кадр: <strong>фото " +
        meta.index +
        " — " +
        guide.title +
        "</strong>";
    } catch (_error) {
      nextShotHint.textContent = "Введите артикул и снимайте по порядку 1 → 4";
    }
  }

  async function addCapturedFile(file) {
    const article = currentArticle();
    if (!validArticle(article)) {
      showToast("Сначала введите артикул");
      return;
    }

    setLoading(true, "Подготовка снимка…");
    let meta;
    try {
      meta = await resolveNextMeta(article);
    } catch (error) {
      setLoading(false);
      showToast(String(error.message || error));
      return;
    }

    const id = String(Date.now()) + "-" + String(meta.index);
    const url = URL.createObjectURL(file);
    pending.push({
      id: id,
      index: meta.index,
      filename: meta.filename,
      relativePath: meta.relative_path,
      blob: file,
      url: url,
    });
    setLoading(false);
    renderPending();
    showToast("Добавлено: " + meta.relative_path);
  }

  function stopCameraStream() {
    if (cameraStream) {
      const tracks = cameraStream.getTracks();
      for (let i = 0; i < tracks.length; i += 1) {
        tracks[i].stop();
      }
      cameraStream = null;
    }
    if (cameraVideo) {
      cameraVideo.srcObject = null;
    }
  }

  function closeCameraModal() {
    if (!cameraModal) return;
    cameraModal.classList.add("hidden");
    cameraModal.setAttribute("aria-hidden", "true");
    document.body.classList.remove("camera-open");
    stopCameraStream();
  }

  function openSystemCamera() {
    if (cameraFallback) {
      cameraFallback.click();
      return;
    }
    showToast("Камера недоступна в этом браузере");
  }

  async function applyShotGuideToModal(index) {
    if (!cameraTitle || !cameraHint || !cameraOverlay) return;
    let guide = null;
    try {
      guide = await fetchShotGuide(index);
    } catch (_err) {
      guide = {
        title: "Фото " + index,
        hint: "Снимайте по стандарту",
        overlay_svg: "",
        example_url: "",
      };
    }
    cameraTitle.textContent = "Фото " + index;
    cameraHint.textContent = guide.hint || guide.title;
    cameraOverlay.innerHTML = guide.overlay_svg || "";
    if (cameraExample) {
      const ghost = guide.ghost_url || "";
      if (ghost) {
        cameraExample.src = ghost + (ghost.indexOf("?") >= 0 ? "&" : "?") + "v=3";
        cameraExample.classList.remove("hidden");
        cameraExample.classList.add("camera-ghost");
        if (cameraHint) {
          cameraHint.textContent = "Совместите кадр с полупрозрачным эталоном";
        }
      } else if (guide.example_url) {
        cameraExample.src = guide.example_url;
        cameraExample.classList.remove("hidden", "camera-ghost");
      } else {
        cameraExample.classList.add("hidden");
        cameraExample.classList.remove("camera-ghost");
      }
    }
  }

  async function startCameraStream() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return false;
    }
    try {
      stopCameraStream();
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: "environment" },
        },
        audio: false,
      });
      if (cameraVideo) {
        cameraVideo.srcObject = cameraStream;
        await cameraVideo.play();
      }
      return true;
    } catch (_error) {
      return false;
    }
  }

  async function openCameraModal() {
    const article = currentArticle();
    if (!validArticle(article)) {
      showToast("Сначала введите артикул");
      return;
    }
    if (!cameraModal) {
      openSystemCamera();
      return;
    }

    let meta;
    try {
      meta = await resolveNextMeta(article);
    } catch (error) {
      showToast(String(error.message || error));
      return;
    }

    await applyShotGuideToModal(meta.index);
    cameraModal.classList.remove("hidden");
    cameraModal.setAttribute("aria-hidden", "false");
    document.body.classList.add("camera-open");

    const started = await startCameraStream();
    if (!started) {
      showToast("Откройте системную камеру кнопкой ниже");
    }
  }

  async function captureFromCamera() {
    if (!cameraVideo || !cameraStream) {
      openSystemCamera();
      return;
    }
    const width = cameraVideo.videoWidth || 1280;
    const height = cameraVideo.videoHeight || 720;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      showToast("Не удалось снять кадр");
      return;
    }
    ctx.drawImage(cameraVideo, 0, 0, width, height);
    const blob = await new Promise(function (resolve) {
      canvas.toBlob(resolve, "image/jpeg", 0.9);
    });
    if (!blob) {
      showToast("Не удалось сохранить кадр");
      return;
    }
    closeCameraModal();
    await addCapturedFile(blob);
  }

  if (openCameraBtn) {
    openCameraBtn.addEventListener("click", function () {
      openCameraModal();
    });
  }

  if (cameraClose) {
    cameraClose.addEventListener("click", closeCameraModal);
  }

  if (cameraCapture) {
    cameraCapture.addEventListener("click", function () {
      captureFromCamera();
    });
  }

  if (cameraSystemBtn) {
    cameraSystemBtn.addEventListener("click", function () {
      closeCameraModal();
      openSystemCamera();
    });
  }

  if (cameraFallback) {
    cameraFallback.addEventListener("change", async function () {
      const file = cameraFallback.files && cameraFallback.files[0];
      cameraFallback.value = "";
      if (!file) return;
      await addCapturedFile(file);
    });
  }

  uploadBtn.addEventListener("click", async function () {
    const article = currentArticle();
    if (!article || pending.length === 0) return;

    const count = pending.length;
    uploadBtn.disabled = true;
    uploadBtn.textContent = "Загрузка " + count + " фото…";
    setLoading(true, "Отправка " + count + " фото на сервер…");

    const formData = new FormData();
    formData.append("article", article);
    formData.append("kind", currentKind());
    formData.append(
      "indices",
      pending
        .map(function (item) {
          return item.index;
        })
        .join(",")
    );
    for (let i = 0; i < pending.length; i += 1) {
      formData.append("files", pending[i].blob, pending[i].filename);
    }

    try {
      const response = await fetch("api/upload", {
        method: "POST",
        body: formData,
      });
      let data = {};
      try {
        data = await response.json();
      } catch (_err) {
        data = {};
      }
      if (!response.ok) {
        throw new Error(data.detail || "Ошибка загрузки");
      }
      for (let i = 0; i < pending.length; i += 1) {
        URL.revokeObjectURL(pending[i].url);
      }
      pending = [];
      renderPending();
      uploadBtn.classList.add("upload-success");
      window.setTimeout(function () {
        uploadBtn.classList.remove("upload-success");
      }, 400);
      const savedCount =
        data.saved && data.saved.length ? data.saved.length : count;
      let toastMsg = "✓ Сохранено: " + savedCount + " фото";
      if (data.points_awarded) {
        toastMsg += " · +" + data.points_awarded + " баллов";
      }
      if (typeof data.balance === "number") {
        const balEl = document.getElementById("points-balance");
        if (balEl) balEl.textContent = String(data.balance);
        if (window.PHOTO_UPLOAD_SESSION) {
          window.PHOTO_UPLOAD_SESSION.points_balance = data.balance;
        }
      }
      showToast(toastMsg);
      await loadQueue();
    } catch (error) {
      showToast(String(error.message || error));
      uploadBtn.disabled = false;
      uploadBtn.textContent = UPLOAD_LABEL;
    } finally {
      setLoading(false);
    }
  });

  articleInput.addEventListener("input", function () {
    window.clearTimeout(lookupTimer);
    window.clearTimeout(searchTimer);
    lookupTimer = window.setTimeout(lookupArticle, 250);
    searchTimer = window.setTimeout(searchArticles, 250);
    renderPending();
  });

  async function loadQueue() {
    if (NET.isVisible && !NET.isVisible()) return;
    queueList.innerHTML = "<p class='muted'>Загрузка списка…</p>";
    const params = new URLSearchParams({ limit: "80", kind: currentKind() });
    if (inStoreOnly && inStoreOnly.checked) {
      params.set("in_store", "1");
    }
    try {
      const response = await netFetch(
        "queue",
        "api/no-photos?" + params.toString()
      );
      if (response.status === 401) {
        queueList.innerHTML =
          "<p class='muted'>Сессия истекла — обновите страницу и войдите снова</p>";
        return;
      }
      if (!response.ok) {
        queueList.innerHTML =
          "<p class='muted'>Не удалось загрузить список (ошибка " +
          response.status +
          ")</p>";
        return;
      }
      const payload = await response.json();
      const rows = Array.isArray(payload) ? payload : payload.items || [];
      const hint = payload.hint || "";

      if (!rows.length) {
        queueList.innerHTML =
          "<p class='muted'>" + (hint || "Список пуст") + "</p>";
        return;
      }

      queueList.innerHTML = "";
      if (payload.source_file) {
        const meta = document.createElement("p");
        meta.className = "queue-meta";
        let label = rows.length + " позиций · " + payload.source_file;
        if (payload.in_store_only && payload.ushk_supplier) {
          label += " · только " + payload.ushk_supplier;
        }
        meta.textContent = label;
        queueList.appendChild(meta);
      }

      for (let i = 0; i < rows.length; i += 1) {
        const row = rows[i];
        const button = document.createElement("button");
        button.type = "button";
        button.className = "queue-item";
        button.innerHTML =
          "<strong>" +
          formatArticleLabel(row.article, row.star) +
          "</strong><span>" +
          row.nomenclature +
          "</span>";
        button.addEventListener("click", function () {
          articleInput.value = row.article;
          if (searchResults) searchResults.classList.add("hidden");
          lookupArticle();
          renderPending();
          const cameraCard = document.querySelector(".card-camera");
          if (cameraCard && cameraCard.scrollIntoView) {
            cameraCard.scrollIntoView({ behavior: "smooth", block: "start" });
          }
        });
        queueList.appendChild(button);
      }
    } catch (error) {
      if (isNetAbort(error)) return;
      queueList.innerHTML =
        "<p class='muted'>Ошибка загрузки списка: " +
        String(error.message || error) +
        "</p>";
    } finally {
      queueSettled = true;
    }
  }

  if (logoutBtn) {
    logoutBtn.addEventListener("click", async function () {
      closeCameraModal();
      await fetch("api/logout", { method: "POST" });
      window.location.reload();
    });
  }

  refreshQueueBtn.addEventListener("click", loadQueue);
  if (inStoreOnly) {
    inStoreOnly.addEventListener("change", loadQueue);
  }

  document.querySelectorAll(".kind-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      const next = tab.getAttribute("data-kind") || "tire";
      if (next === currentKind()) return;
      setProductKind(next, true);
    });
  });
  let savedKind = "tire";
  try {
    savedKind = window.localStorage.getItem(KIND_STORAGE_KEY) || "tire";
  } catch (_err) {
    savedKind = "tire";
  }
  setProductKind(savedKind, false);

  renderPending();
  loadQueue();
  window.setTimeout(function () {
    if (queueSettled) return;
    clientBeacon("queue_timeout", { reason: "loadQueue_not_settled" });
  }, QUEUE_WATCH_MS);

  // --- Магазин: вкладки Товары / Файлы ---
  const sessionRole =
    (window.PHOTO_UPLOAD_SESSION && window.PHOTO_UPLOAD_SESSION.role) || "";
  if (sessionRole === "store") {
    const uploadBar = document.getElementById("upload-bar");
    const listingsList = document.getElementById("listings-list");
    const listingsFilter = document.getElementById("listings-filter");
    const listingsMeta = document.getElementById("listings-meta");
    const photosList = document.getElementById("photos-list");
    const photosFilter = document.getElementById("photos-filter");

    async function catalogApi(url, options) {
      const key = String(url).split("?")[0];
      const method = (options && options.method) || "GET";
      if (method !== "GET" && NET.invalidateApiMutation) {
        NET.invalidateApiMutation(url);
      }
      if (
        method === "GET" &&
        NET.cachedJsonFetch &&
        (key === "api/admin/listings" || key === "api/admin/photos")
      ) {
        const result = await NET.cachedJsonFetch(key, url, options || {});
        if (!result.ok) {
          throw new Error(result.data.detail || "Ошибка " + result.status);
        }
        return result.data;
      }
      const res = await netFetch(key, url, options || {});
      const data = await res.json().catch(function () {
        return {};
      });
      if (!res.ok) {
        throw new Error(data.detail || "Ошибка " + res.status);
      }
      return data;
    }

    function formatPrice(value) {
      if (value === null || value === undefined || value === "") return "—";
      const n = Number(value);
      if (!isFinite(n)) return "—";
      return String(Math.round(n));
    }

    async function saveManualPrice(article, price, clear) {
      return catalogApi("api/admin/manual-price", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          article: article,
          price: clear ? null : price,
          clear: !!clear,
        }),
      });
    }

    async function loadListings() {
      if (!listingsList || !listingsFilter) return;
      if (activeStoreTab !== "listings") return;
      if (NET.isVisible && !NET.isVisible()) return;
      listingsList.textContent = "Загрузка…";
      if (listingsMeta) listingsMeta.textContent = "";
      const fd = new FormData(listingsFilter);
      const params = new URLSearchParams();
      params.set("q", String(fd.get("q") || ""));
      params.set("has_photos", String(fd.get("has_photos") || ""));
      params.set("limit", "80");
      if (fd.get("only_manual")) params.set("only_manual", "1");
      try {
        const data = await catalogApi(
          "api/admin/listings?" + params.toString()
        );
        listingsList.innerHTML = "";
        const items = data.items || [];
        const total = data.total != null ? data.total : items.length;
        if (listingsMeta) {
          let label = "Показано " + items.length;
          if (total > items.length) label += " из " + total;
          else label = total + " позиций";
          listingsMeta.textContent =
            label + " · уточните поиск при необходимости";
        }
        if (!items.length) {
          listingsList.textContent = "Ничего не найдено";
          return;
        }
        items.forEach(function (item) {
          const row = document.createElement("div");
          row.className = "admin-row listing-row";
          const left = document.createElement("div");
          left.className = "listing-main";
          const photoLabel =
            item.photo_count > 0
              ? "фото: " +
                item.photo_count +
                (item.folders && item.folders.length
                  ? " · " + item.folders.join(", ")
                  : "")
              : "без фото";
          left.innerHTML =
            "<strong>" +
            item.article +
            "</strong>" +
            '<div class="meta">' +
            (item.nomenclature || "без названия") +
            "</div>" +
            '<div class="meta">' +
            photoLabel +
            (item.incoming != null
              ? " · вход. " + formatPrice(item.incoming)
              : "") +
            (item.price_rule ? " · " + item.price_rule : "") +
            "</div>";

          const prices = document.createElement("div");
          prices.className = "listing-prices";
          const calc = document.createElement("div");
          calc.className = "meta";
          calc.textContent = "Расчёт: " + formatPrice(item.calculated_price);
          prices.appendChild(calc);

          const inputWrap = document.createElement("label");
          inputWrap.className = "field listing-price-field";
          inputWrap.innerHTML = "<span>Ручная</span>";
          const input = document.createElement("input");
          input.type = "number";
          input.inputMode = "numeric";
          input.min = "1";
          input.step = "10";
          input.placeholder = "авто";
          if (item.manual_price != null) {
            input.value = String(Math.round(Number(item.manual_price)));
          }
          inputWrap.appendChild(input);
          prices.appendChild(inputWrap);

          const actions = document.createElement("div");
          actions.className = "actions";
          const saveBtn = document.createElement("button");
          saveBtn.type = "button";
          saveBtn.className = "btn btn-primary";
          saveBtn.textContent = "Сохранить";
          saveBtn.addEventListener("click", async function () {
            const raw = String(input.value || "").trim();
            if (!raw) {
              showToast("Введите цену или нажмите Сбросить");
              return;
            }
            try {
              await saveManualPrice(item.article, Number(raw), false);
              showToast("Цена " + item.article + " сохранена");
              if (NET.invalidateApiMutation) {
                NET.invalidateApiMutation("api/admin/listings");
              }
              loadListings();
            } catch (err) {
              showToast(String(err.message || err));
            }
          });
          const clearBtn = document.createElement("button");
          clearBtn.type = "button";
          clearBtn.className = "btn btn-ghost";
          clearBtn.textContent = "Сбросить";
          clearBtn.addEventListener("click", async function () {
            try {
              await saveManualPrice(item.article, null, true);
              showToast("Ручная цена снята");
              if (NET.invalidateApiMutation) {
                NET.invalidateApiMutation("api/admin/listings");
              }
              loadListings();
            } catch (err) {
              showToast(String(err.message || err));
            }
          });
          actions.appendChild(saveBtn);
          actions.appendChild(clearBtn);
          prices.appendChild(actions);
          row.appendChild(left);
          row.appendChild(prices);
          listingsList.appendChild(row);
        });
      } catch (err) {
        if (isNetAbort(err)) return;
        listingsList.textContent = String(err.message || err);
      }
    }

    async function loadPhotos() {
      if (!photosList || !photosFilter) return;
      if (activeStoreTab !== "photos") return;
      if (NET.isVisible && !NET.isVisible()) return;
      photosList.textContent = "Загрузка…";
      const fd = new FormData(photosFilter);
      const q =
        "folder=" +
        encodeURIComponent(String(fd.get("folder") || "")) +
        "&article=" +
        encodeURIComponent(String(fd.get("article") || ""));
      try {
        const data = await catalogApi("api/admin/photos?" + q);
        photosList.innerHTML = "";
        if (!data.items || !data.items.length) {
          photosList.textContent = "Ничего не найдено";
          return;
        }
        data.items.forEach(function (f) {
          const row = document.createElement("div");
          row.className = "admin-row";
          const left = document.createElement("div");
          left.style.display = "flex";
          left.style.gap = "10px";
          left.style.alignItems = "center";
          const img = document.createElement("img");
          img.className = "admin-thumb";
          img.dataset.src = "/photos/" + f.relative_path;
          img.alt = f.filename;
          img.decoding = "async";
          left.appendChild(img);
          const text = document.createElement("div");
          text.innerHTML =
            "<strong>" +
            f.relative_path +
            "</strong>" +
            '<div class="meta">' +
            Math.round(f.size / 1024) +
            " КБ</div>";
          left.appendChild(text);
          row.appendChild(left);
          const del = document.createElement("button");
          del.type = "button";
          del.className = "btn btn-ghost";
          del.textContent = "Удалить";
          del.addEventListener("click", async function () {
            if (!window.confirm("Удалить " + f.relative_path + "?")) return;
            try {
              await catalogApi("api/admin/photos/delete", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ relative_path: f.relative_path }),
              });
              showToast("Удалено");
              if (NET.invalidateApiMutation) {
                NET.invalidateApiMutation("api/admin/photos");
              }
              loadPhotos();
            } catch (err) {
              showToast(String(err.message || err));
            }
          });
          row.appendChild(del);
          photosList.appendChild(row);
        });
        if (NET.attachLazyThumbs) {
          NET.attachLazyThumbs(photosList, NET.THUMB_MAX || 3);
        }
      } catch (err) {
        if (isNetAbort(err)) return;
        photosList.textContent = String(err.message || err);
      }
    }

    function activateStoreTab(id) {
      activeStoreTab = id;
      document.querySelectorAll(".store-tabs .admin-tab").forEach(function (t) {
        t.classList.toggle("active", t.getAttribute("data-tab") === id);
      });
      document.querySelectorAll(".store-panel").forEach(function (panel) {
        panel.classList.toggle("hidden", panel.id !== "tab-" + id);
      });
      if (uploadBar) {
        uploadBar.classList.toggle("hidden", id !== "upload");
      }
      if (id === "listings") loadListings();
      if (id === "photos") loadPhotos();
    }

    const debouncedStoreTab =
      NET.debounce && NET.debounce(activateStoreTab, 280);

    document.querySelectorAll(".store-tabs .admin-tab").forEach(function (tab) {
      tab.addEventListener("click", function () {
        const id = tab.getAttribute("data-tab");
        if (NET.cancelKey) {
          NET.cancelKey("api/admin/listings");
          NET.cancelKey("api/admin/photos");
        }
        window.clearTimeout(storeTabTimer);
        if (debouncedStoreTab) {
          debouncedStoreTab(id);
        } else {
          storeTabTimer = window.setTimeout(function () {
            activateStoreTab(id);
          }, 280);
        }
      });
    });

    if (listingsFilter) {
      listingsFilter.addEventListener("submit", function (event) {
        event.preventDefault();
        loadListings();
      });
    }
    if (photosFilter) {
      photosFilter.addEventListener("submit", function (event) {
        event.preventDefault();
        loadPhotos();
      });
    }
  }
})();
