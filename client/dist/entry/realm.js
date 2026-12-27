import { files } from '../bundles/art_data.js';

// Entry art loads before authentication and before the game catalog is available.
function art(logical) {
  const [file] = files[logical];
  return new URL('../assets/custom/' + file, import.meta.url).href;
}
const palace = art('entry/sky_palace.png');
document.documentElement.style.setProperty('--vie-palace', 'url("' + palace + '")');

class RealmMark extends HTMLElement {
  connectedCallback() {
    if (this.firstElementChild) return;
    this.innerHTML = `
      <svg aria-hidden="true" viewBox="0 0 240 64" fill="currentColor">
        <g id="vie-plume">
          <path d="M8 18Q22 32 65 29Q80 27 96 36L109 50Q92 39 72 39Q29 40 8 18Z"/>
          <path d="M30 36Q47 42 70 41Q88 40 103 49Q89 45 75 47Q49 51 30 36M60 50Q70 51 80 49Q94 47 103 52Q89 51 83 54Q72 58 60 50"/>
          <path d="M49 23L52 18L54 23L60 25L54 26L52 31L50 26L44 25Z"/>
        </g>
        <use href="#vie-plume" transform="translate(240) scale(-1 1)"/>
        <path d="M97 22L110 29L120 9L130 29L143 22L136 38H104ZM105 40H135L133 44H107Z"/>
        <path d="M120 0L123 5L120 10L117 5ZM97 16L100 19L97 22L94 19ZM143 16L146 19L143 22L140 19Z"/>
        <path d="M120 45L128 52L120 62L112 52Z" fill="#235785" stroke="currentColor" stroke-width="2"/>
        <path d="M120 22L124 31L120 35L116 31Z" fill="white"/>
      </svg>
      <span class="realm-name">Bang Bang</span>
      <span class="realm-vie">VIE</span>`;
  }
}
customElements.define('vie-realm-mark', RealmMark);
