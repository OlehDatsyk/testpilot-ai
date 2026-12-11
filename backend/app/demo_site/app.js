// Demo Shop - a deliberately small practice target for TestPilot AI.
// KNOWN, INTENTIONAL BUG (for demonstrating failure analysis): the cart rejects a quantity of 10 although
// the stated rule is "between 1 and 10". Boundary-value tests find it.
(function () {
  "use strict";
  var USER = "demo@testpilot.dev";
  var PASS = "Demo-Pass-123";
  var PRODUCTS = { mug: ["TestPilot mug", 12.0], shirt: ["Bug hunter T-shirt", 25.0], sticker: ["Green check sticker", 3.5] };
  var store = window.sessionStorage;

  function $(id) { return document.getElementById(id); }
  function show(el, text) { el.textContent = text; el.hidden = false; }
  function hide(el) { el.textContent = ""; el.hidden = true; }

  var loginForm = $("login-form");
  if (loginForm) {
    loginForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var email = $("email").value.trim();
      var password = $("password").value;
      var err = $("login-error");
      if (!email || !password) return show(err, "Email and password are required.");
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return show(err, "Enter a valid email address.");
      if (email.toLowerCase() !== USER || password !== PASS) return show(err, "Incorrect email or password.");
      store.setItem("demo-user", email);
      window.location.href = "shop.html";
    });
    return;
  }

  // ---- shop page ----
  var user = store.getItem("demo-user");
  if (!user) { window.location.href = "index.html"; return; }
  $("user-email").textContent = user;
  var cart = {};
  var discount = 0;

  $("logout").addEventListener("click", function () {
    store.removeItem("demo-user");
    window.location.href = "index.html";
  });

  function render() {
    var body = $("cart-body");
    body.innerHTML = "";
    var count = 0, total = 0;
    Object.keys(cart).forEach(function (sku) {
      var qty = cart[sku];
      count += qty;
      total += qty * PRODUCTS[sku][1];
      var tr = document.createElement("tr");
      tr.setAttribute("data-testid", "cart-row-" + sku);
      var name = document.createElement("td"); name.textContent = PRODUCTS[sku][0];
      var q = document.createElement("td");
      var input = document.createElement("input");
      input.type = "number"; input.value = String(qty); input.setAttribute("data-testid", "qty-" + sku);
      input.setAttribute("aria-label", "Quantity of " + PRODUCTS[sku][0]);
      input.addEventListener("change", function () { setQty(sku, input.value); });
      q.appendChild(input);
      var line = document.createElement("td"); line.textContent = (qty * PRODUCTS[sku][1]).toFixed(2);
      line.setAttribute("data-testid", "line-" + sku);
      var rm = document.createElement("td");
      var btn = document.createElement("button"); btn.type = "button"; btn.textContent = "Remove";
      btn.setAttribute("data-testid", "remove-" + sku);
      btn.addEventListener("click", function () { delete cart[sku]; render(); });
      rm.appendChild(btn);
      tr.append(name, q, line, rm);
      body.appendChild(tr);
    });
    $("cart-count").textContent = String(count);
    $("cart-empty").hidden = count > 0;
    $("cart-total").textContent = (total * (1 - discount)).toFixed(2);
  }

  function setQty(sku, raw) {
    var err = $("qty-error");
    var qty = Number(raw);
    // BUG (intentional): should be qty > 10.
    if (!Number.isInteger(qty) || qty < 1 || qty >= 10) {
      show(err, "Quantity must be between 1 and 10.");
      render();
      return;
    }
    hide(err);
    cart[sku] = qty;
    render();
  }

  document.querySelectorAll("[data-add]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var sku = btn.getAttribute("data-add");
      cart[sku] = Math.min((cart[sku] || 0) + 1, 10);
      hide($("qty-error"));
      render();
    });
  });

  $("discount-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var code = $("discount").value.trim().toUpperCase();
    var msg = $("discount-msg");
    if (code === "SAVE10") { discount = 0.1; msg.textContent = "Discount SAVE10 applied: 10% off."; }
    else if (!code) { discount = 0; msg.textContent = "Enter a discount code."; }
    else { discount = 0; msg.textContent = "This discount code is not valid."; }
    render();
  });

  $("checkout-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var err = $("checkout-error");
    var name = $("full-name").value.trim();
    var zip = $("zip").value.trim();
    if (Object.keys(cart).length === 0) return show(err, "Your cart is empty.");
    if (!name) return show(err, "Full name is required.");
    if (!/^\d{5}$/.test(zip)) return show(err, "Postcode must be exactly 5 digits.");
    if (!$("terms").checked) return show(err, "You must accept the terms.");
    hide(err);
    show($("order-confirmation"), "Thank you, " + name + "! Your order total is " + $("cart-total").textContent + ".");
    cart = {}; discount = 0; render();
  });

  render();
})();
