document.addEventListener("DOMContentLoaded", function () {
  // Light / dark theme
  const themeRoot = document.documentElement;
  const themeMedia = window.matchMedia("(prefers-color-scheme: dark)");
  const THEME_KEY = "studyhub-theme";

  function currentTheme() {
    return themeRoot.getAttribute("data-bs-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme, persist) {
    themeRoot.setAttribute("data-bs-theme", theme);
    themeRoot.style.colorScheme = theme;
    const nextLabel = theme === "dark" ? "light" : "dark";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      button.setAttribute("aria-label", "Switch to " + nextLabel + " mode");
      button.setAttribute("title", "Switch to " + nextLabel + " mode");
      button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    });
    document.querySelectorAll("[data-theme-set]").forEach(function (button) {
      const isCurrent = button.dataset.themeSet === theme;
      button.classList.toggle("is-active", isCurrent);
      button.setAttribute("aria-pressed", isCurrent ? "true" : "false");
    });
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, theme);
      } catch (error) {
        /* storage can be disabled; the page still switches for this visit */
      }
    }
    document.dispatchEvent(
      new CustomEvent("studyhub:themechange", { detail: { theme: theme } })
    );
  }

  document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
    });
  });

  document.querySelectorAll("[data-theme-set]").forEach(function (button) {
    button.addEventListener("click", function () {
      applyTheme(button.dataset.themeSet === "dark" ? "dark" : "light", true);
    });
  });

  // Follow the operating system only until the student picks a theme.
  function onSystemThemeChange(event) {
    let saved = null;
    try {
      saved = localStorage.getItem(THEME_KEY);
    } catch (error) {
      saved = null;
    }
    if (saved === "dark" || saved === "light") return;
    applyTheme(event.matches ? "dark" : "light", false);
  }
  if (typeof themeMedia.addEventListener === "function") {
    themeMedia.addEventListener("change", onSystemThemeChange);
  } else if (typeof themeMedia.addListener === "function") {
    themeMedia.addListener(onSystemThemeChange);
  }

  applyTheme(currentTheme(), false);

  // Keep other open tabs of the app in step.
  window.addEventListener("storage", function (event) {
    if (event.key !== THEME_KEY) return;
    if (event.newValue !== "dark" && event.newValue !== "light") return;
    applyTheme(event.newValue, false);
  });

  // Toast notifications
  document.querySelectorAll(".toast").forEach(function (element) {
    const delay = parseInt(element.dataset.bsDelay || "4200", 10);
    new bootstrap.Toast(element, { autohide: true, delay: delay }).show();
  });

  // Mobile sidebar
  const body = document.body;
  const sidebarToggle = document.getElementById("sidebarToggle");
  const sidebarBackdrop = document.getElementById("sidebarBackdrop");
  const sidebar = document.getElementById("sidebar");

  function closeSidebar() {
    body.classList.remove("sidebar-open");
  }

  if (sidebarToggle) {
    sidebarToggle.addEventListener("click", function () {
      body.classList.toggle("sidebar-open");
    });
  }
  if (sidebarBackdrop) sidebarBackdrop.addEventListener("click", closeSidebar);
  if (sidebar) {
    sidebar.querySelectorAll("a.side-link").forEach(function (link) {
      link.addEventListener("click", closeSidebar);
    });
  }
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeSidebar();
  });

  // Auto-submit filter/status selects
  document.querySelectorAll("[data-auto-submit]").forEach(function (select) {
    select.addEventListener("change", function () {
      if (select.form) {
        if (typeof select.form.requestSubmit === "function") {
          select.form.requestSubmit();
        } else {
          select.form.submit();
        }
      }
    });
  });

  // Shared delete confirmation modal
  const deleteModal = document.getElementById("deleteModal");
  if (deleteModal) {
    deleteModal.addEventListener("show.bs.modal", function (event) {
      const trigger = event.relatedTarget;
      if (!trigger) return;
      const form = document.getElementById("deleteForm");
      const name = document.getElementById("deleteName");
      const detail = document.getElementById("deleteDetail");
      if (form) form.action = trigger.getAttribute("data-delete-action") || "#";
      if (name) name.textContent = trigger.getAttribute("data-delete-name") || "this record";
      if (detail) {
        detail.textContent =
          trigger.getAttribute("data-delete-detail") ||
          "This action cannot be undone.";
      }
    });
  }

  // Populate the task edit modal from data attributes
  const taskModal = document.getElementById("taskEditModal");
  if (taskModal) {
    taskModal.addEventListener("show.bs.modal", function (event) {
      const trigger = event.relatedTarget;
      if (!trigger || !trigger.dataset.action) return;
      let data = {};
      try {
        data = JSON.parse(trigger.dataset.task || "{}");
      } catch (error) {
        data = {};
      }
      const form = document.getElementById("taskEditForm");
      if (!form) return;
      form.action = trigger.dataset.action;
      const setValue = function (id, value) {
        const field = form.querySelector("#" + id);
        if (field) field.value = value == null ? "" : value;
      };
      setValue("edit_title", data.title || "");
      setValue("edit_description", data.description || "");
      setValue("edit_course", data.course_id || "");
      setValue("edit_due_date", data.due_date || "");
      setValue("edit_priority", data.priority || "Medium");
      setValue("edit_status", data.status || "Pending");
    });
  }

  // Open a modal requested by the server (validation errors, deep links)
  const openModalId = document.body.dataset.openModal;
  if (openModalId) {
    const modalElement = document.getElementById(openModalId);
    if (modalElement) {
      bootstrap.Modal.getOrCreateInstance(modalElement).show();
    }
  }

  // Submit spinner for forms that create or change data
  document.querySelectorAll("form").forEach(function (form) {
    if (form.classList.contains("status-form")) return;
    form.addEventListener("submit", function () {
      const button = form.querySelector('button[type="submit"]');
      if (!button || button.disabled) return;
      button.dataset.originalHtml = button.innerHTML;
      button.disabled = true;
      button.innerHTML =
        '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Working…';
    });
  });

  window.addEventListener("pageshow", function () {
    document.querySelectorAll("button[data-original-html]").forEach(function (button) {
      button.disabled = false;
      button.innerHTML = button.dataset.originalHtml;
      delete button.dataset.originalHtml;
    });
  });
});
