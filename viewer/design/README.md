# Viewer design system

The viewer uses the **Yumday** design system: neo-brutalist, with flat colours,
2px ink borders, hard offset shadows and light mode only. It is two plain CSS
files that `viewer.py` puts into the page when it starts, so restart it after a
change. No build step or outside requests.

- [tokens.css](tokens.css): Yumday's colours, type, spacing, radii and shadows.
- [components.css](components.css): the components below.
- `fonts/`: Archivo Black and Space Grotesk (Latin, SIL Open Font License, see
  the `OFL-*.txt` files). The viewer serves them itself.

## Rules

- Components use tokens, not their own colours or sizes.
- Borders and shadows are ink, with no blur, gradients or transparency.
- Anything you press is at least `--tap` high, moves toward its shadow on hover
  and lies flat when pressed or current.
- State is never shown by colour alone: a badge says what is wrong in words.
- Keep it usable on a phone first. Cards fill as many columns as fit.

## Components

| Component | Markup | Use |
| --- | --- | --- |
| Title | `<h1 class="title">` | Page heading. |
| Tabs | `<nav class="tabs">` of links | People or full video. |
| Chips | `<nav class="chips">` of links | Days, newest first, each in its weekday colour (`day-mon` to `day-sun`). |
| Player | `<div class="player" id="player">` | Holds the video being watched. |
| Cards | `<ul class="cards">` of `<li class="card">` | One per recording. `is-playing` marks the current one. |
| Play link | `<a class="card-play" data-play>` | Wraps a playable card. |
| Picture | `.card-picture` | Thumbnail, or a play mark when there is none. |
| Body | `.card-body`, `.card-time`, `.card-meta` | Time and size under the picture. |
| Badge | `.badge.badge-pending`, `.badge.badge-unavailable` | Not ready yet, or cannot be played here. |
| Empty, footnote | `.empty`, `.footnote` | No recordings, and the time zone. |

The current tab or day has `aria-current="page"`.
