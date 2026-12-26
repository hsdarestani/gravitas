(globalThis.GQPages?.define || ((name, mount) => mount()))('about-page', function (pageLife) {
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));

let overviewTitle = document.title;
let overviewActive = true;
const views = [...document.querySelectorAll("[data-view]")];
const viewLinks = document.querySelectorAll("[data-view-link]");

function showView(focus = false) {
  const id = location.hash.slice(1);
  if (id === "main" && focus) return;
  const target = document.getElementById(id);
  const activeView = target?.closest("[data-view]") || views[0];
  const heading = activeView.querySelector("h1");
  for (const view of views) view.hidden = view !== activeView;
  for (const link of viewLinks) {
    if (link.hash === "#" + activeView.id) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  for (const link of document.querySelectorAll(".index-list a[href^='#']")) {
    if (link.hash === "#" + id) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
  if (overviewActive) overviewTitle = document.title;
  overviewActive = activeView.id === "about";
  document.title = overviewActive ? overviewTitle : heading.textContent + " · GraviQuest";
  if (target && target !== activeView && activeView.contains(target)) {
    target.scrollIntoView({ block: "start" });
    if (focus) {
      target.setAttribute("tabindex", "-1");
      target.focus({ preventScroll: true });
    }
  } else {
    window.scrollTo(0, 0);
    if (focus) heading.focus({ preventScroll: true });
  }
}

listen(window, "hashchange", () => showView(true));
showView();
});
