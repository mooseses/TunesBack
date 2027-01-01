// The brand logos on the pages about one app, drawn by the app's own brands.js.

import { brandIcon } from "./assets/brands.js";

for (const el of document.querySelectorAll("[data-brand]")) {
  el.querySelector(".tile-logo").append(brandIcon(el.dataset.brand, 88));
}
