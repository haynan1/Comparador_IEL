document.querySelectorAll(".multi-select").forEach((multiSelect) => {
  const summary = multiSelect.querySelector("summary");
  const allOption = multiSelect.querySelector("[data-status-all]");
  const statusOptions = Array.from(multiSelect.querySelectorAll("[data-status-option]"));

  function updateSummary() {
    const selected = statusOptions
      .filter((option) => option.checked)
      .map((option) => option.value);

    if (!selected.length || allOption.checked) {
      summary.textContent = "Todos os status da base geral";
      return;
    }

    summary.textContent = selected.length <= 2 ? selected.join(", ") : `${selected.length} status selecionados`;
  }

  allOption.addEventListener("change", () => {
    if (allOption.checked) {
      statusOptions.forEach((option) => {
        option.checked = false;
      });
    } else if (!statusOptions.some((option) => option.checked)) {
      allOption.checked = true;
    }
    updateSummary();
  });

  statusOptions.forEach((option) => {
    option.addEventListener("change", () => {
      if (option.checked) {
        allOption.checked = false;
      }
      if (!statusOptions.some((item) => item.checked)) {
        allOption.checked = true;
      }
      updateSummary();
    });
  });

  updateSummary();
});
