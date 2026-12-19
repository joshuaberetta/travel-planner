/* Small shared helpers: the place picker and live filters. No build step. */
(function () {
  "use strict";

  // --- Place picker: clicking a search result fills the hidden fields. ---
  function pickerFields(picker) {
    const get = (suffix) => picker.querySelector(`input[name$="place_${suffix}"]`);
    return {
      id: get("id"), name: get("name"), city: get("city"), country: get("country"),
      lat: get("lat"), lng: get("lng"), source: get("source"), source_id: get("source_id"),
    };
  }

  function setPicked(picker, place) {
    const f = pickerFields(picker);
    f.id.value = place.place_id || "";
    f.name.value = place.name || "";
    f.city.value = place.city || "";
    f.country.value = place.country || "";
    f.lat.value = place.lat ?? "";
    f.lng.value = place.lng ?? "";
    f.source.value = place.source || "";
    f.source_id.value = place.source_id || "";
    const label = [place.name, place.city !== place.name ? place.city : "", place.country]
      .filter(Boolean).join(", ");
    picker.querySelector("[data-place-label]").textContent = label;
    picker.querySelector("[data-place-chosen]").hidden = !label;
    const input = picker.querySelector("[data-place-input]");
    input.hidden = !!label;
    input.value = "";
    picker.querySelector("[data-place-results]").innerHTML = "";
  }

  document.addEventListener("click", (ev) => {
    const result = ev.target.closest("[data-place]");
    if (result) {
      const picker = result.closest("[data-place-picker]");
      setPicked(picker, JSON.parse(result.dataset.place));
      return;
    }
    const clear = ev.target.closest("[data-place-clear]");
    if (clear) {
      const picker = clear.closest("[data-place-picker]");
      setPicked(picker, {});
      picker.querySelector("[data-place-input]").focus();
    }
  });

  // Enter in the search box should search, not submit the whole form.
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.matches("[data-place-input]")) {
      ev.preventDefault();
      const first = ev.target.closest("[data-place-picker]").querySelector("[data-place]");
      if (first) first.click();
    }
  });

  // --- Live filters for map and timeline pages. ---
  window.TravelFilters = {
    query() {
      const form = document.querySelector("[data-live-filters]");
      if (!form) return "";
      const params = new URLSearchParams(new FormData(form));
      for (const [k, v] of [...params.entries()]) if (!v) params.delete(k);
      return params.toString();
    },
    onChange(callback) {
      const form = document.querySelector("[data-live-filters]");
      if (!form) return;
      const run = () => {
        const q = this.query();
        history.replaceState(null, "", q ? `?${q}` : location.pathname);
        callback(q);
      };
      form.addEventListener("change", run);
      form.addEventListener("submit", (ev) => { ev.preventDefault(); run(); });
    },
    async fetchData(dataUrl) {
      const q = this.query();
      const resp = await fetch(q ? `${dataUrl}?${q}` : dataUrl, { credentials: "same-origin" });
      if (!resp.ok) throw new Error(`Data request failed: ${resp.status}`);
      return resp.json();
    },
  };
})();
