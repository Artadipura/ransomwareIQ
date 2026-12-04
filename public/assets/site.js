// Perilaku bersama semua halaman: garis header saat digulir dan menu di layar kecil.
(function () {
  const root = document.documentElement;
  const splash = document.querySelector(".splash");
  if (splash && root.classList.contains("intro")) {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const finish = () => {
      if (!root.classList.contains("intro")) return;
      try {
        sessionStorage.setItem("riq-intro", "1");
      } catch (e) {}
      splash.classList.add("is-leaving");
      setTimeout(() => root.classList.remove("intro"), 700);
    };
    // Sekitar tiga detik supaya logo dan nama sempat terbaca. Klik atau tombol apa pun melewatinya.
    setTimeout(finish, reduced ? 1200 : 3200);
    splash.addEventListener("click", finish);
    window.addEventListener("keydown", finish, { once: true });
  }
})();

(function () {
  const header = document.querySelector(".site-header");
  if (!header) return;

  const onScroll = () => header.classList.toggle("is-scrolled", window.scrollY > 4);
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });

  const toggle = header.querySelector(".menu-toggle");
  if (toggle) {
    toggle.addEventListener("click", () => {
      const open = header.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", String(open));
    });
  }
})();
