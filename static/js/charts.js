/* Shared Chart.js defaults: recessive grid, text inks for labels, thin marks. */
(function () {
  if (!window.Chart) return;
  Chart.defaults.font.family = '"Plus Jakarta Sans", system-ui, sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = "#475467";
  Chart.defaults.borderColor = "#EAECF0";
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
  Chart.defaults.plugins.legend.labels.boxWidth = 8;
  Chart.defaults.plugins.tooltip.backgroundColor = "#101828";
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.cornerRadius = 8;
  Chart.defaults.elements.bar.borderRadius = 4;
  Chart.defaults.elements.line.borderWidth = 2;
  Chart.defaults.maintainAspectRatio = false;
  window.BB_COLORS = { primary: "#B42318", blue: "#2E90FA", grey: "#98A2B3" };
})();
