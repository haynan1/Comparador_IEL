function setupTheme() {
  const toggle = document.querySelector(".theme-toggle");
  const label = document.querySelector(".theme-text");

  function syncThemeLabel() {
    const isDark = document.documentElement.dataset.theme === "dark";
    if (label) {
      label.textContent = isDark ? "Modo claro" : "Modo escuro";
    }
  }

  if (toggle) {
    toggle.addEventListener("click", () => {
      const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = nextTheme;
      localStorage.setItem("theme", nextTheme);
      syncThemeLabel();
    });
  }

  syncThemeLabel();
}

function setupSidebar() {
  const toggle = document.querySelector(".sidebar-toggle");

  function syncSidebarToggle() {
    if (!toggle) return;
    const isCollapsed = document.documentElement.dataset.sidebar === "collapsed";
    const label = isCollapsed ? "Abrir menu lateral" : "Fechar menu lateral";
    toggle.setAttribute("aria-label", label);
    toggle.setAttribute("title", label);
    toggle.setAttribute("aria-expanded", String(!isCollapsed));
  }

  if (toggle) {
    toggle.addEventListener("click", () => {
      const nextState = document.documentElement.dataset.sidebar === "collapsed" ? "open" : "collapsed";
      document.documentElement.dataset.sidebar = nextState;
      localStorage.setItem("sidebar", nextState);
      syncSidebarToggle();
    });
  }

  syncSidebarToggle();
}

function setupMultiSelects() {
  document.querySelectorAll(".multi-select").forEach((multiSelect) => {
    const summary = multiSelect.querySelector("summary");
    const allOption = multiSelect.querySelector("[data-status-all]");
    const statusOptions = Array.from(multiSelect.querySelectorAll("[data-status-option]"));

    if (!summary || !allOption) {
      return;
    }

    function updateSummary() {
      const selected = statusOptions
        .filter((option) => option.checked)
        .map((option) => option.value);

      const text =
        !selected.length || allOption.checked
          ? "Todos os status da base geral"
          : selected.length <= 2
          ? selected.join(", ")
          : `${selected.length} status selecionados`;

      const textNode = Array.from(summary.childNodes).find((n) => n.nodeType === Node.TEXT_NODE);
      if (textNode) {
        textNode.nodeValue = text;
      } else {
        summary.insertBefore(document.createTextNode(text), summary.firstChild);
      }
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

    document.addEventListener("click", (event) => {
      if (!multiSelect.contains(event.target)) {
        multiSelect.removeAttribute("open");
      }
    });

    updateSummary();
  });
}

function setupDropZone() {
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("files");
  const fileList = document.getElementById("drop-files");

  if (!dropZone || !fileInput) return;

  function updateFileList(files) {
    if (!fileList) return;
    fileList.innerHTML = "";
    Array.from(files).forEach((file) => {
      const tag = document.createElement("span");
      tag.className = "drop-file-tag";
      tag.textContent = file.name;
      fileList.appendChild(tag);
    });
  }

  fileInput.addEventListener("change", () => {
    updateFileList(fileInput.files);
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-over");
  });

  dropZone.addEventListener("dragleave", (e) => {
    if (!dropZone.contains(e.relatedTarget)) {
      dropZone.classList.remove("drag-over");
    }
  });

  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("drag-over");
    const dt = e.dataTransfer;
    if (dt && dt.files.length) {
      const dataTransfer = new DataTransfer();
      Array.from(dt.files).forEach((f) => dataTransfer.items.add(f));
      fileInput.files = dataTransfer.files;
      updateFileList(dataTransfer.files);
    }
  });
}

function setupFormLoading() {
  document.querySelectorAll("form[data-loading]").forEach((form) => {
    const btn = form.querySelector("button[type='submit']");
    if (!btn) return;
    const loadingText = form.dataset.loading;
    form.addEventListener("submit", () => {
      btn.textContent = loadingText;
      btn.disabled = true;
    });
  });
}

function setupClearRecordsModal() {
  const form = document.querySelector("[data-confirm-clear]");
  const modal = document.querySelector("[data-clear-modal]");
  const cancelButton = document.querySelector("[data-clear-cancel]");
  const confirmButton = document.querySelector("[data-clear-confirm]");
  let confirmed = false;
  let lastFocused = null;

  if (!form || !modal || !cancelButton || !confirmButton) return;

  function openModal() {
    lastFocused = document.activeElement;
    modal.hidden = false;
    document.body.classList.add("modal-open");
    cancelButton.focus();
  }

  function closeModal() {
    modal.hidden = true;
    document.body.classList.remove("modal-open");
    if (lastFocused && typeof lastFocused.focus === "function") {
      lastFocused.focus();
    }
  }

  form.addEventListener("submit", (event) => {
    if (confirmed) return;
    event.preventDefault();
    openModal();
  });

  cancelButton.addEventListener("click", closeModal);

  confirmButton.addEventListener("click", () => {
    confirmed = true;
    confirmButton.disabled = true;
    confirmButton.textContent = "Limpando...";
    form.requestSubmit();
  });

  modal.addEventListener("click", (event) => {
    if (event.target === modal) {
      closeModal();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (!modal.hidden && event.key === "Escape") {
      closeModal();
    }
  });
}

function setupLimitControl() {
  const displayInput = document.querySelector("[data-limit-display]");
  const formFields = Array.from(document.querySelectorAll("[data-limit-field]"));
  const storageKey = "limitYears";

  if (!displayInput && !formFields.length) return;

  function normalizeLimit(value) {
    const parsed = Number(String(value || "").replace(",", "."));
    if (!Number.isFinite(parsed) || parsed <= 0) {
      return "2";
    }
    return String(Math.min(parsed, 50));
  }

  function syncFields(value) {
    const normalized = normalizeLimit(value);
    if (displayInput) {
      displayInput.value = normalized;
    }
    formFields.forEach((field) => {
      field.value = normalized;
    });
    localStorage.setItem(storageKey, normalized);
  }

  const savedValue = localStorage.getItem(storageKey);
  syncFields(savedValue || (displayInput ? displayInput.value : formFields[0].value));

  if (displayInput) {
    displayInput.addEventListener("input", () => {
      syncFields(displayInput.value);
    });
    displayInput.addEventListener("blur", () => {
      syncFields(displayInput.value);
    });
  }
}

function setupExceededDetailFilter() {
  const filter = document.querySelector("[data-detail-status-filter]");
  const people = Array.from(document.querySelectorAll("[data-person-statuses]"));
  const visiblePeople = document.querySelector("[data-detail-visible-people]");
  const visibleContracts = document.querySelector("[data-detail-visible-contracts]");
  const emptyState = document.querySelector("[data-detail-filter-empty]");
  const exportFields = Array.from(document.querySelectorAll("[data-detail-status-export]"));

  if (!filter || !people.length) return;

  function applyFilter() {
    const selected = filter.value;
    exportFields.forEach((field) => {
      field.value = selected;
    });
    let peopleCount = 0;
    let contractCount = 0;

    people.forEach((person) => {
      const statuses = (person.dataset.personStatuses || "")
        .split("||")
        .map((status) => status.trim())
        .filter(Boolean);
      const matches = selected === "__all__" || statuses.includes(selected);
      person.hidden = !matches;

      person.querySelectorAll("[data-contract-status]").forEach((row) => {
        row.classList.toggle("matching-status", selected !== "__all__" && row.dataset.contractStatus === selected);
      });

      if (matches) {
        peopleCount += 1;
        contractCount += Number(person.dataset.contractCount || 0);
      }
    });

    if (visiblePeople) visiblePeople.textContent = String(peopleCount);
    if (visibleContracts) visibleContracts.textContent = String(contractCount);
    if (emptyState) emptyState.hidden = peopleCount > 0;
  }

  filter.addEventListener("change", applyFilter);
  applyFilter();
}

function openTargetedDetail() {
  function openFromHash() {
    const hash = window.location.hash;
    if (!hash || hash.length < 2) return;
    let target;
    try {
      target = document.querySelector(hash);
    } catch (error) {
      return;
    }
    if (target && target.tagName === "DETAILS") {
      target.open = true;
      target.scrollIntoView({ block: "start" });
    }
  }

  openFromHash();
  window.addEventListener("hashchange", openFromHash);
}

setupTheme();
setupSidebar();
openTargetedDetail();
setupMultiSelects();
setupDropZone();
setupFormLoading();
setupClearRecordsModal();
setupLimitControl();
setupExceededDetailFilter();
