(function () {
  "use strict";

  const tbody = document.getElementById("line-items-body");
  const addBtn = document.getElementById("add-line-item-btn");
  const calcDisplay = document.getElementById("client-calc-total");
  const lineCountBadge = document.getElementById("line-items-count");

  if (!tbody) return;

  function parseNumeric(val) {
    if (!val) return NaN;
    const cleaned = String(val)
      .replace(/₹|INR|RS\.?/gi, "")
      .replace(/,/g, "")
      .trim();
    if (!cleaned) return NaN;
    const num = Number(cleaned);
    return Number.isFinite(num) ? num : NaN;
  }

  function formatINR(amount) {
    if (!Number.isFinite(amount)) return "—";
    return "₹" + amount.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function recomputeSummary() {
    const rows = tbody.querySelectorAll("tr.line-item-row");
    let sum = 0;
    let hasRows = rows.length > 0;
    rows.forEach((row) => {
      const totalInput = row.querySelector('input[name="item_line_total[]"]');
      const qtyInput = row.querySelector('input[name="item_quantity[]"]');
      const unitInput = row.querySelector('input[name="item_unit_price[]"]');
      const val = parseNumeric(totalInput ? totalInput.value : "");
      if (Number.isFinite(val)) {
        sum += val;
      } else {
        const q = parseNumeric(qtyInput ? qtyInput.value : "");
        const u = parseNumeric(unitInput ? unitInput.value : "");
        if (Number.isFinite(q) && Number.isFinite(u)) {
          sum += q * u;
        }
      }
    });
    if (lineCountBadge) {
      lineCountBadge.textContent = String(rows.length);
    }
    if (calcDisplay) {
      calcDisplay.textContent = hasRows ? formatINR(sum) : "Line items not checked";
    }
  }

  function createRow() {
    const tr = document.createElement("tr");
    tr.className = "line-item-row";
    tr.innerHTML = `
      <td><input type="text" name="item_sku[]" class="form-control form-control-sm" placeholder="SKU"></td>
      <td><input type="text" name="item_description[]" class="form-control form-control-sm" placeholder="Item description" required></td>
      <td><input type="text" name="item_quantity[]" class="form-control form-control-sm text-end calc-trigger" placeholder="0" required></td>
      <td><input type="text" name="item_unit_price[]" class="form-control form-control-sm text-end calc-trigger" placeholder="0.00" required></td>
      <td><input type="text" name="item_line_total[]" class="form-control form-control-sm text-end calc-trigger" placeholder="0.00" required></td>
      <td class="text-center">
        <button type="button" class="btn btn-sm btn-outline-danger remove-row-btn" title="Remove row">&times;</button>
      </td>
    `;
    return tr;
  }

  if (addBtn) {
    addBtn.addEventListener("click", function () {
      tbody.appendChild(createRow());
      recomputeSummary();
    });
  }

  tbody.addEventListener("click", function (ev) {
    const btn = ev.target.closest(".remove-row-btn");
    if (!btn) return;
    const row = btn.closest("tr.line-item-row");
    if (row) {
      row.remove();
      recomputeSummary();
    }
  });

  tbody.addEventListener("input", function (ev) {
    if (ev.target.classList.contains("calc-trigger")) {
      recomputeSummary();
    }
  });
})();
