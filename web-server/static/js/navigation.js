const menuButton = document.querySelector(".menu-toggle");
const menu = document.getElementById("site-nav");

function setMenuOpen(open) {
    menu.classList.toggle("is-open", open);
    menuButton.setAttribute("aria-expanded", String(open));
    menuButton.setAttribute("aria-label", open ? "Close menu" : "Open menu");
}

menuButton.addEventListener("click", () => {
    setMenuOpen(menuButton.getAttribute("aria-expanded") !== "true");
});

menu.addEventListener("click", event => {
    if (event.target.closest("a")) {
        setMenuOpen(false);
    }
});

document.addEventListener("keydown", event => {
    if (event.key === "Escape" && menuButton.getAttribute("aria-expanded") === "true") {
        setMenuOpen(false);
        menuButton.focus();
    }
});

const installLink = document.querySelector(".nav-install");
const appDisplay = window.matchMedia(
    "(display-mode: standalone), (display-mode: minimal-ui), (display-mode: window-controls-overlay)"
);

function updateInstallVisibility() {
    installLink.hidden = appDisplay.matches || navigator.standalone === true;
}

updateInstallVisibility();
appDisplay.addEventListener("change", updateInstallVisibility);
window.addEventListener("pageshow", updateInstallVisibility);
