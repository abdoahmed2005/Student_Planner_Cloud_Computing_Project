document.addEventListener("DOMContentLoaded", function () {
  const canvas = document.getElementById("progressChart");
  const data = window.studyDashboard;
  if (!canvas || !data || typeof Chart === "undefined") return;

  let chart = null;

  function palette() {
    const root = document.documentElement;
    const styles = getComputedStyle(root);
    const css = function (name, fallback) {
      return styles.getPropertyValue(name).trim() || fallback;
    };
    const dark = root.getAttribute("data-bs-theme") === "dark";
    return {
      pending: css("--slate", "#94a3b8"),
      inProgress: css("--sky", "#0ea5e9"),
      completed: css("--green", "#16a34a"),
      tooltipBg: dark ? "#1e293b" : "#0f172a",
      tooltipBorder: dark ? "rgba(148, 163, 184, 0.45)" : "transparent",
    };
  }

  function render() {
    if (chart) chart.destroy();
    const colors = palette();
    chart = new Chart(canvas, {
      type: "doughnut",
      data: {
        labels: ["Pending", "In progress", "Completed"],
        datasets: [
          {
            data: [data.pending, data.in_progress, data.completed],
            backgroundColor: [colors.pending, colors.inProgress, colors.completed],
            borderWidth: 0,
            hoverOffset: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: true,
        cutout: "74%",
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: colors.tooltipBg,
            borderColor: colors.tooltipBorder,
            borderWidth: 1,
            padding: 10,
            displayColors: true,
            callbacks: {
              label: function (context) {
                return " " + context.label + ": " + context.parsed;
              },
            },
          },
        },
      },
    });
  }

  render();
  document.addEventListener("studyhub:themechange", render);
});
