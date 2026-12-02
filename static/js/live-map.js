/* BloodBridge live map: polls map.json every 2 s and updates Leaflet layers in place.
 *
 * Privacy: donors who have not accepted arrive from the server only as an
 * approximate area (geohash cell centre + radius) and are drawn as faded
 * circles. Accepted donors arrive with a live position and are drawn as a
 * moving marker with a dashed line to the hospital.
 */
(function () {
  "use strict";

  const STATUS_STYLE = {
    PAGED:        { color: "#B54708", fill: "#FEF0C7", opacity: 0.55 },
    DECLINED:     { color: "#98A2B3", fill: "#F2F4F7", opacity: 0.35 },
    NO_RESPONSE:  { color: "#98A2B3", fill: "#F2F4F7", opacity: 0.35 },
    STOOD_DOWN:   { color: "#98A2B3", fill: "#F2F4F7", opacity: 0.3 },
    DEFERRED_AT_SCREENING: { color: "#B42318", fill: "#FEE4E2", opacity: 0.4 },
  };
  const DARK_STATUS_STYLE = {
    PAGED:        { color: "#F79009", fill: "#F79009", opacity: 0.22 },
    DECLINED:     { color: "#475467", fill: "#475467", opacity: 0.15 },
    NO_RESPONSE:  { color: "#475467", fill: "#475467", opacity: 0.15 },
    STOOD_DOWN:   { color: "#475467", fill: "#475467", opacity: 0.12 },
    DEFERRED_AT_SCREENING: { color: "#F04438", fill: "#F04438", opacity: 0.2 },
  };

  function hospitalIcon(dark) {
    const bg = dark ? "#F04438" : "#B42318";
    return L.divIcon({
      className: "",
      html: '<div class="bb-hospital-marker" style="background:' + bg + '"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.5" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg></div>',
      iconSize: [34, 34], iconAnchor: [17, 17],
    });
  }

  function donorIcon(status, dark) {
    const arrived = status === "ARRIVED" || status === "DONATED";
    const color = arrived ? (dark ? "#32D583" : "#027A48") : (dark ? "#36BFFA" : "#026AA2");
    return L.divIcon({
      className: "",
      html: '<div class="bb-donor-marker" style="background:' + color + ';border-color:' + (dark ? "#0B0D12" : "#fff") + '"></div>',
      iconSize: [16, 16], iconAnchor: [8, 8],
    });
  }

  function init(el) {
    const dark = el.dataset.theme === "dark";
    const map = L.map(el, { zoomControl: true, attributionControl: true, scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    map.setView([12.9716, 77.5946], 12);

    const layers = { hospital: null, radius: null, rings: [], donors: new Map() };
    let fitted = false;

    function upsertDonor(d, hosp) {
      const key = d.id;
      let entry = layers.donors.get(key);
      if (d.kind === "area") {
        const st = (dark ? DARK_STATUS_STYLE : STATUS_STYLE)[d.status] || STATUS_STYLE.PAGED;
        if (entry && entry.kind !== "area") { entry.remove(); entry = null; }
        if (!entry) {
          const c = L.circle([d.lat, d.lng], { radius: d.radius_m, weight: 1.5, color: st.color, fillColor: st.fill, fillOpacity: st.opacity, opacity: 0.8 });
          c.bindTooltip(d.id + " · " + d.status_label + (d.area ? " · " + d.area + " area" : ""));
          c.addTo(map);
          entry = { kind: "area", layer: c, remove() { map.removeLayer(c); } };
          layers.donors.set(key, entry);
        } else {
          entry.layer.setStyle({ color: st.color, fillColor: st.fill, fillOpacity: st.opacity });
          entry.layer.setTooltipContent(d.id + " · " + d.status_label + (d.area ? " · " + d.area + " area" : ""));
        }
        return;
      }
      // live: moving marker + dashed route line to the hospital
      if (entry && entry.kind !== "live") { entry.remove(); entry = null; }
      const tip = (d.label || d.id) + " · " + d.status_label + (d.remaining_km != null ? " · " + d.remaining_km + " km away" : "");
      if (!entry) {
        const line = L.polyline([[d.lat, d.lng], [hosp.lat, hosp.lng]], { color: dark ? "#36BFFA" : "#026AA2", weight: 2, dashArray: "6 6", opacity: 0.8 }).addTo(map);
        const m = L.marker([d.lat, d.lng], { icon: donorIcon(d.status, dark), keyboard: false }).bindTooltip(tip).addTo(map);
        entry = { kind: "live", marker: m, line, status: d.status, remove() { map.removeLayer(m); map.removeLayer(line); } };
        layers.donors.set(key, entry);
      } else {
        entry.marker.setLatLng([d.lat, d.lng]);
        entry.marker.setTooltipContent(tip);
        entry.line.setLatLngs([[d.lat, d.lng], [hosp.lat, hosp.lng]]);
        if (entry.status !== d.status) { entry.marker.setIcon(donorIcon(d.status, dark)); entry.status = d.status; }
      }
      const done = d.status === "ARRIVED" || d.status === "DONATED";
      entry.line.setStyle({ opacity: done ? 0 : 0.8 });
    }

    async function refresh() {
      try {
        const res = await fetch(el.dataset.mapUrl, { headers: { "Accept": "application/json" }, credentials: "same-origin" });
        if (!res.ok) return;
        const data = await res.json();
        const h = data.hospital;
        if (!layers.hospital) {
          layers.hospital = L.marker([h.lat, h.lng], { icon: hospitalIcon(dark), zIndexOffset: 1000 }).bindTooltip(h.name).addTo(map);
          if (dark) {
            [2, 4, 6, 8, 10].forEach(function (km) {
              layers.rings.push(L.circle([h.lat, h.lng], { radius: km * 1000, color: "#F04438", weight: 1, opacity: 0.18, fill: false, interactive: false }).addTo(map));
            });
          }
        }
        const rMeters = data.radius_km * 1000;
        if (!layers.radius) {
          layers.radius = L.circle([h.lat, h.lng], { radius: rMeters, color: dark ? "#F04438" : "#B42318", weight: 1.5, dashArray: "4 6", fill: false, opacity: 0.6, interactive: false }).addTo(map);
        } else if (layers.radius.getRadius() !== rMeters) {
          layers.radius.setRadius(rMeters);
          fitted = false;
        }
        const seen = new Set();
        data.donors.forEach(function (d) { seen.add(d.id); upsertDonor(d, h); });
        layers.donors.forEach(function (entry, key) { if (!seen.has(key)) { entry.remove(); layers.donors.delete(key); } });
        if (!fitted) { map.fitBounds(layers.radius.getBounds(), { padding: [16, 16] }); fitted = true; }
      } catch (e) { /* transient network error: try again next tick */ }
    }

    refresh();
    setInterval(refresh, 2000);
    setTimeout(function () { map.invalidateSize(); }, 300);
  }

  function boot() {
    document.querySelectorAll("[data-map-url]").forEach(init);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
