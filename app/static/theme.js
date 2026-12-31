{
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const saved = () => localStorage.getItem("theme");
  const current = () => saved() ?? (system.matches ? "dark" : "light");
  const apply = () => {
    root.style.colorScheme = saved() ?? "";
    const button = document.getElementById("theme");
    if (!button) return;
    const dark = current() === "dark";
    button.querySelector("use").setAttribute("href", dark ? "#i-sun" : "#i-moon");
    button.title = dark ? "Passa al tema chiaro" : "Passa al tema scuro";
    button.setAttribute("aria-label", button.title);
  };
  apply();
  system.addEventListener("change", apply);
  addEventListener("storage", apply);
  addEventListener("DOMContentLoaded", () => {
    apply();
    document.getElementById("theme").addEventListener("click", () => {
      localStorage.setItem("theme", current() === "dark" ? "light" : "dark");
      apply();
    });
  });
}
