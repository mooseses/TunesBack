// The picture that asks for a player to be plugged in: a cable from this computer slides into an iPod,
// its screen lights up, and its plays run down the cable to become bars on the computer. It loops
// (styles.css, "plug-") until TunesBack has found a player. Without motion it shows the two connected.

const CABLE = "M218 163 H232 C262 163 246 244 288 244 H318 C338 244 344 238 344 226"; // from the computer, to under the iPod
const BARS = [22, 38, 30, 48, 26]; // the computer's screen: your recap

export function plugPicture() {
  const div = document.createElement("div");
  div.className = "plug";
  div.setAttribute("role", "img");
  div.setAttribute("aria-label", "A cable from this computer going into an iPod");
  div.innerHTML = `<svg viewBox="0 0 440 256" aria-hidden="true">
    <ellipse class="plug-ground" cx="126" cy="176" rx="112" ry="5"/>
    <g class="plug-computer">
      <rect class="plug-case" x="40" y="44" width="172" height="112" rx="10"/>
      <rect class="plug-screen" x="48" y="52" width="156" height="96" rx="4"/>
      ${BARS.map((height, i) => `<rect class="plug-bar" style="--i:${i}" x="${74 + i * 22}" y="${132 - height}" width="14" height="${height}" rx="3"/>`).join("")}
      <path class="plug-line" d="M70 134 H182"/>
      <path class="plug-case" d="M24 156 H228 L220 169 Q219 171 215 171 H37 Q33 171 32 169 Z"/>
      <path class="plug-notch" d="M108 156 H144 L141 160 H111 Z"/>
    </g>
    <path class="plug-cable" d="${CABLE}"/>
    <rect class="plug-end" x="211" y="158.5" width="14" height="9" rx="2"/>
    <clipPath id="plug-above"><rect x="330" y="180" width="28" height="47"/></clipPath>
    <g clip-path="url(#plug-above)"><path class="plug-cable plug-moves" d="M344 212 V250"/></g>
    <g class="plug-moves">
      <rect class="plug-pins" x="331" y="191" width="26" height="9" rx="1.5"/>
      <rect class="plug-end" x="326" y="198" width="36" height="15" rx="4"/>
    </g>
    <path class="plug-flow" d="${CABLE} V199"/>
    <g class="plug-player">
      <rect class="plug-body" x="292" y="10" width="104" height="172" rx="13"/>
      <rect class="plug-port" x="329" y="179" width="30" height="3" rx="1"/>
      <rect class="plug-glass" x="302" y="20" width="84" height="64" rx="5"/>
      <g class="plug-lit">
        <rect class="plug-glow" x="302" y="20" width="84" height="64" rx="5"/>
        <path class="plug-note" d="M338 63 V41 L356 37.5 V59"/>
        <circle class="plug-dot" cx="333.5" cy="63" r="4.5"/><circle class="plug-dot" cx="351.5" cy="59" r="4.5"/>
      </g>
      <circle class="plug-wheel" cx="344" cy="133" r="35"/>
      <circle class="plug-button" cx="344" cy="133" r="13"/>
      <g class="plug-marks">
        <path d="M338.5 106 h11"/>
        <path d="M366.5 130 v6 l4 -3 z M372.5 130 v6 M321.5 130 v6 l-4 -3 z M315.5 130 v6"/>
        <path d="M341 157.5 v5 l4 -2.5 z M347 157.5 v5"/>
      </g>
    </g>
  </svg>`;
  return div;
}
