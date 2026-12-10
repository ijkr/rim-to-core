// Sort and filter the waypoint cards on the home page.
// Each card's <li> carries its values as data- attributes (see card_data in tools/build.py).
// The choice is kept in the address bar, so a sorted or filtered view can be shared.
(function () {
  var form = document.getElementById("card-tools");
  var list = document.getElementById("cards");
  if (!form || !list) return;

  var sortBy = document.getElementById("sort-by");
  var orderButton = document.getElementById("sort-order");
  var filters = {
    class: document.getElementById("filter-class"),
    colour: document.getElementById("filter-colour"),
    shape: document.getElementById("filter-shape"),
  };
  var count = document.getElementById("card-count");
  var reset = document.getElementById("card-reset");
  var noMatch = document.getElementById("no-match");
  var items = Array.prototype.slice.call(list.children);

  var STATS = {
    damage: { label: "Damage potential", unit: "" },
    shield: { label: "Shield strength", unit: "" },
    hyperdrive: { label: "Hyperdrive range", unit: " LY" },
    manoeuvrability: { label: "Manoeuvrability", unit: "" },
    jump: { label: "Jump", unit: " LY" },
    slots: { label: "Slots as found", unit: "" },
  };

  function value(item, key) {
    return parseFloat(item.getAttribute("data-" + key)) || 0;
  }

  function format(key, n) {
    if (key === "jump" || key === "slots") return Math.round(n).toLocaleString("en");
    return n.toLocaleString("en", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  }

  // Range of each stat across every card, for the small bar under the sorted value.
  var ranges = {};
  Object.keys(STATS).forEach(function (key) {
    var values = items.map(function (item) { return value(item, key); })
      .filter(function (n) { return n > 0; });
    ranges[key] = { min: Math.min.apply(null, values), max: Math.max.apply(null, values) };
  });

  function orderLabel(key, order) {
    if (key === "wp") return order === "desc" ? "Newest first" : "Oldest first";
    return order === "desc" ? "High to low" : "Low to high";
  }

  function showStat(item, key) {
    var body = item.querySelector(".card-body");
    var line = body.querySelector(".card-stat");
    if (!STATS[key]) {
      if (line) line.hidden = true;
      return;
    }
    if (!line) {
      line = document.createElement("p");
      line.className = "card-stat";
      line.innerHTML = '<span class="card-stat-text"></span><span class="card-stat-bar" aria-hidden="true"><span></span></span>';
      var slots = body.querySelector(".card-slots");
      body.insertBefore(line, slots);
    }
    var n = value(item, key);
    var range = ranges[key];
    var share = range.max > range.min ? (n - range.min) / (range.max - range.min) : 1;
    line.querySelector(".card-stat-text").textContent =
      STATS[key].label + ": " + format(key, n) + STATS[key].unit;
    line.querySelector(".card-stat-bar span").style.width = (8 + share * 92).toFixed(1) + "%";
    line.hidden = false;
  }

  function state() {
    return {
      sort: sortBy.value,
      order: orderButton.getAttribute("data-order"),
      class: filters.class.value,
      colour: filters.colour.value,
      shape: filters.shape.value,
    };
  }

  function apply() {
    var s = state();
    var direction = s.order === "asc" ? 1 : -1;
    var sorted = items.slice().sort(function (a, b) {
      var diff = value(a, s.sort) - value(b, s.sort);
      if (diff === 0) diff = value(a, "wp") - value(b, "wp");
      return diff * direction;
    });
    var shown = 0;
    sorted.forEach(function (item) {
      var match = Object.keys(filters).every(function (key) {
        return !s[key] || item.getAttribute("data-" + key) === s[key];
      });
      item.hidden = !match;
      if (match) shown += 1;
      showStat(item, s.sort);
      list.appendChild(item);
    });

    orderButton.textContent = orderLabel(s.sort, s.order);
    count.textContent = shown === items.length
      ? items.length + " ships"
      : "Showing " + shown + " of " + items.length + " ships";
    noMatch.hidden = shown > 0;

    var params = new URLSearchParams();
    if (s.sort !== "wp") params.set("sort", s.sort);
    if (s.order !== "desc") params.set("order", s.order);
    Object.keys(filters).forEach(function (key) { if (s[key]) params.set(key, s[key]); });
    var query = params.toString();
    reset.hidden = !query;
    history.replaceState(null, "", location.pathname + (query ? "?" + query : "") + location.hash);
  }

  function setSelect(select, wanted) {
    if (wanted && Array.prototype.some.call(select.options, function (o) { return o.value === wanted; })) {
      select.value = wanted;
    }
  }

  var params = new URLSearchParams(location.search);
  setSelect(sortBy, params.get("sort"));
  orderButton.setAttribute("data-order", params.get("order") === "asc" ? "asc" : "desc");
  Object.keys(filters).forEach(function (key) { setSelect(filters[key], params.get(key)); });

  form.addEventListener("change", apply);
  form.addEventListener("submit", function (event) { event.preventDefault(); });
  orderButton.addEventListener("click", function () {
    var next = orderButton.getAttribute("data-order") === "desc" ? "asc" : "desc";
    orderButton.setAttribute("data-order", next);
    apply();
  });
  sortBy.addEventListener("change", function () {
    // A new stat starts with the best ships first.
    orderButton.setAttribute("data-order", "desc");
  });
  reset.addEventListener("click", function () {
    sortBy.value = "wp";
    orderButton.setAttribute("data-order", "desc");
    Object.keys(filters).forEach(function (key) { filters[key].value = ""; });
    apply();
    sortBy.focus();
  });

  form.hidden = false;
  apply();
})();
