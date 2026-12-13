(function (global) {
  "use strict";

  var pageVisible = !document.hidden;
  /** @type {Map<string, AbortController>} */
  var controllers = new Map();
  /** @type {Map<string, {expires:number,data:*,etag:string}>} */
  var jsonCache = new Map();
  var THUMB_MAX = 3;
  var CACHE_TTL_MS = 45000;

  document.addEventListener("visibilitychange", function () {
    pageVisible = !document.hidden;
    if (!pageVisible) {
      controllers.forEach(function (ctrl) {
        try {
          ctrl.abort();
        } catch (_err) {}
      });
      controllers.clear();
    }
  });

  function cancelKey(key) {
    var prev = controllers.get(key);
    if (prev) {
      try {
        prev.abort();
      } catch (_err) {}
    }
    var ctrl = new AbortController();
    controllers.set(key, ctrl);
    return ctrl.signal;
  }

  function clearKey(key) {
    controllers.delete(key);
  }

  function isVisible() {
    return pageVisible;
  }

  function isAbort(err) {
    return (
      err &&
      (err.name === "AbortError" ||
        String(err.message || "").indexOf("aborted") >= 0)
    );
  }

  async function guardedFetch(key, url, options) {
    if (!pageVisible && key !== "upload") {
      throw new DOMException("page hidden", "AbortError");
    }
    var signal = cancelKey(key);
    var opts = Object.assign({}, options || {}, { signal: signal });
    try {
      var res = await fetch(url, opts);
      clearKey(key);
      return res;
    } catch (err) {
      clearKey(key);
      throw err;
    }
  }

  function debounce(fn, ms) {
    var timer = null;
    return function () {
      var self = this;
      var args = arguments;
      window.clearTimeout(timer);
      timer = window.setTimeout(function () {
        fn.apply(self, args);
      }, ms);
    };
  }

  function attachLazyThumbs(container, maxConcurrent) {
    if (!container) return;
    var cap = maxConcurrent || THUMB_MAX;
    var imgs = container.querySelectorAll("img.admin-thumb[data-src]");
    if (!imgs.length) return;
    var loading = 0;

    function loadOne(img) {
      if (!img || !img.dataset.src || loading >= cap) return;
      loading += 1;
      img.src = img.dataset.src;
      img.removeAttribute("data-src");
      var done = function () {
        loading = Math.max(0, loading - 1);
        pump();
      };
      img.addEventListener("load", done, { once: true });
      img.addEventListener("error", done, { once: true });
    }

    function pump() {
      if (loading >= cap) return;
      for (var i = 0; i < imgs.length && loading < cap; i += 1) {
        var img = imgs[i];
        if (!img.dataset.src) continue;
        loadOne(img);
      }
    }

    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (en) {
            if (en.isIntersecting) loadOne(en.target);
          });
        },
        { rootMargin: "120px" }
      );
      imgs.forEach(function (img) {
        io.observe(img);
      });
    } else {
      pump();
    }
  }

  function invalidateCache(prefix) {
    if (!prefix) {
      jsonCache.clear();
      return;
    }
    jsonCache.forEach(function (_entry, key) {
      if (key.indexOf(prefix) >= 0) jsonCache.delete(key);
    });
  }

  function invalidateApiMutation(path) {
    var key = String(path).split("?")[0];
    invalidateCache(key);
    if (key.indexOf("photos") >= 0) invalidateCache("api/admin/photos");
    if (key.indexOf("manual-price") >= 0 || key.indexOf("listings") >= 0) {
      invalidateCache("api/admin/listings");
    }
  }

  async function cachedJsonFetch(key, url, options, ttlMs) {
    var ttl = ttlMs || CACHE_TTL_MS;
    var cached = jsonCache.get(url);
    if (cached && Date.now() < cached.expires && cached.data !== undefined) {
      return { ok: true, status: 200, data: cached.data, fromCache: true };
    }
    var opts = Object.assign({}, options || {});
    if (cached && cached.etag) {
      var headers = Object.assign({}, opts.headers || {});
      headers["If-None-Match"] = cached.etag;
      opts.headers = headers;
    }
    var res = await guardedFetch(key, url, opts);
    if (res.status === 304 && cached && cached.data !== undefined) {
      jsonCache.set(url, {
        expires: Date.now() + ttl,
        data: cached.data,
        etag: cached.etag || "",
      });
      return { ok: true, status: 200, data: cached.data, fromCache: true };
    }
    var data = await res.json().catch(function () {
      return {};
    });
    if (res.ok) {
      jsonCache.set(url, {
        expires: Date.now() + ttl,
        data: data,
        etag: res.headers.get("ETag") || "",
      });
    }
    return { ok: res.ok, status: res.status, data: data, fromCache: false };
  }

  global.PHOTO_NET = {
    guardedFetch: guardedFetch,
    cancelKey: cancelKey,
    clearKey: clearKey,
    isVisible: isVisible,
    isAbort: isAbort,
    debounce: debounce,
    attachLazyThumbs: attachLazyThumbs,
    cachedJsonFetch: cachedJsonFetch,
    invalidateCache: invalidateCache,
    invalidateApiMutation: invalidateApiMutation,
    THUMB_MAX: THUMB_MAX,
    CACHE_TTL_MS: CACHE_TTL_MS,
  };
})(window);
