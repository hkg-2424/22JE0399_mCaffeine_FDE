(function () {
  "use strict";

  const tbody = document.getElementById("line-items-body");
  const addBtn = document.getElementById("add-line-item-btn");
  const printedInput = document.querySelector('input[name="document_total"]');
  const printedDisplay = document.getElementById("client-printed-total");
  const calcDisplay = document.getElementById("client-calc-total");
  const discDisplay = document.getElementById("client-discrepancy");
  const banner = document.getElementById("client-validation-banner");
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
    const sign = amount < 0 ? "-" : "";
    return (
      sign +
      "₹" +
      Math.abs(amount).toLocaleString("en-IN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    );
  }

  function recomputeSummary() {
    const rows = tbody.querySelectorAll("tr.line-item-row");
    let sumPaise = 0;
    let rowErrors = 0;
    const hasRows = rows.length > 0;

    rows.forEach((row) => {
      const qtyInput = row.querySelector('input[name="item_quantity[]"]');
      const unitInput = row.querySelector('input[name="item_unit_price[]"]');
      const totalInput = row.querySelector('input[name="item_line_total[]"]');
      const checkCell = row.querySelector(".row-check-cell");

      const q = parseNumeric(qtyInput ? qtyInput.value : "");
      const u = parseNumeric(unitInput ? unitInput.value : "");
      const lt = parseNumeric(totalInput ? totalInput.value : "");

      const validNums = Number.isFinite(q) && q > 0 && Number.isFinite(u) && u > 0 && Number.isFinite(lt) && lt > 0;
      const computedPaise = Number.isFinite(q) && q > 0 && Number.isFinite(u) && u > 0 ? Math.round(q * u * 100) : NaN;
      const linePaise = Number.isFinite(lt) && lt > 0 ? Math.round(lt * 100) : NaN;

      if (Number.isFinite(linePaise)) {
        sumPaise += linePaise;
      } else if (Number.isFinite(computedPaise)) {
        sumPaise += computedPaise;
      }

      if (checkCell) {
        if (!validNums) {
          rowErrors += 1;
          row.classList.add("table-danger");
          checkCell.innerHTML = '<div class="fw-medium">—</div><span class="badge bg-danger">Invalid (&gt; 0)</span>';
        } else {
          const diffPaise = Math.abs(computedPaise - linePaise);
          if (diffPaise <= 100) {
            row.classList.remove("table-danger");
            checkCell.innerHTML =
              '<div class="fw-medium">' +
              formatINR(computedPaise / 100) +
              '</div><span class="badge bg-success">OK</span>';
          } else {
            rowErrors += 1;
            row.classList.add("table-danger");
            checkCell.innerHTML =
              '<div class="fw-medium">' +
              formatINR(computedPaise / 100) +
              '</div><span class="badge bg-danger">Diff ' +
              formatINR(diffPaise / 100) +
              "</span>";
          }
        }
      }
    });

    if (lineCountBadge) {
      lineCountBadge.textContent = String(rows.length);
    }

    const printedVal = parseNumeric(printedInput ? printedInput.value : "");
    const printedPaise = Number.isFinite(printedVal) ? Math.round(printedVal * 100) : NaN;

    if (printedDisplay) {
      printedDisplay.textContent = Number.isFinite(printedPaise) ? formatINR(printedPaise / 100) : "—";
    }
    if (calcDisplay) {
      calcDisplay.textContent = hasRows ? formatINR(sumPaise / 100) : "Line items not checked";
    }

    let totalMismatch = false;
    if (discDisplay) {
      if (hasRows && Number.isFinite(printedPaise)) {
        const diff = printedPaise - sumPaise;
        totalMismatch = Math.abs(diff) > 100;
        discDisplay.textContent = formatINR(diff / 100);
        discDisplay.className = "fw-bold " + (totalMismatch ? "text-danger" : "text-success");
      } else {
        discDisplay.textContent = "—";
        discDisplay.className = "fw-bold";
      }
    }

    if (banner) {
      const msgs = [];
      if (rowErrors > 0) msgs.push(rowErrors + " line item row(s) have invalid numbers or math mismatches.");
      if (totalMismatch) msgs.push("Printed total does not match calculated line sum within ₹1.00.");
      if (msgs.length > 0) {
        banner.textContent = msgs.join(" ");
        banner.classList.remove("d-none");
      } else {
        banner.textContent = "";
        banner.classList.add("d-none");
      }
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
      <td class="text-end small row-check-cell"><span class="badge bg-secondary">Pending</span></td>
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
      const next = row.nextElementSibling;
      if (next && next.classList.contains("server-row-error")) next.remove();
      row.remove();
      recomputeSummary();
    }
  });

  tbody.addEventListener("input", function (ev) {
    if (ev.target.classList.contains("calc-trigger")) {
      recomputeSummary();
    }
  });

  if (printedInput) {
    printedInput.addEventListener("input", recomputeSummary);
  }

  recomputeSummary();
})();
