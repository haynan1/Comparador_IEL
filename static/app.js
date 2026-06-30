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

  if (toggle) {
    toggle.addEventListener("click", () => {
      const nextState = document.documentElement.dataset.sidebar === "collapsed" ? "open" : "collapsed";
      document.documentElement.dataset.sidebar = nextState;
      localStorage.setItem("sidebar", nextState);
    });
  }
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

setupTheme();
setupSidebar();
setupMultiSelects();
setupDropZone();
setupFormLoading();
