// Petites améliorations d'interface ; tout fonctionne aussi sans JavaScript.
document.addEventListener("DOMContentLoaded", () => {
  // Bouton « Coller » : visible seulement si le navigateur permet de lire le presse-papiers.
  document.querySelectorAll("[data-paste]").forEach((button) => {
    if (!navigator.clipboard || !navigator.clipboard.readText) return;
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        const text = (await navigator.clipboard.readText()).trim();
        const input = document.getElementById(button.dataset.paste);
        if (text && input) { input.value = text; input.focus(); }
      } catch (_) { /* accès refusé : l'utilisateur colle à la main */ }
    });
  });

  // Indicateur de chargement pendant l'analyse, et pas de double envoi.
  document.querySelectorAll("form[data-loading]").forEach((form) => {
    form.addEventListener("submit", () => form.classList.add("loading"));
  });

  // Confirmation avant suppression.
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });
});
