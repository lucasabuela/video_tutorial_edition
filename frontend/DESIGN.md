# Design

The look of the interface and the rules for its components. The reasons are in [decision 0010](../docs/decisions/0010-visual-identity.md); the reference is the static mockup [`docs/design/mockup.html`](../docs/design/mockup.html), which loads the real tokens. Open it in a browser; the bar at the bottom switches views and themes.

**The pilot departs from this document:** it uses the Astryx component library and shows one screen at a time instead of the sidebar and the tabs below. See the update in [decision 0010](../docs/decisions/0010-visual-identity.md). The principles, the tokens and the timeline rules still apply.

## Principles

- Sober: hierarchy and states first, no decoration. One action color, the CentraleSupélec plum.
- A color never says a state alone: it always comes with a label.
- The interface never offers an action the server will refuse.
- Light and dark themes: check every component in both.
- Computers only, from about 1024 px wide.
- Text shown to users is in French; code and comments in English.

## Tokens

Defined once in [`src/styles/tokens.css`](src/styles/tokens.css). Components use the variables and never hard-code a value.

| Group | Variables | Use |
|---|---|---|
| Surfaces | `--bg`, `--surface`, `--tint` | page, cards and panels, user messages and selection |
| Text and lines | `--ink`, `--muted`, `--line`, `--line-strong` | text, secondary text, borders |
| Action | `--action`, `--on-action` | primary buttons, selection, active tab, timeline segments |
| States | `--success`, `--warning`, `--danger` | done, needs attention (proposed cut, contradiction, unsaved changes), failed |
| Spacing | `--s-1` to `--s-6` | 4, 8, 12, 16, 24, 32 px |
| Radii | `--r-sm`, `--r-md`, `--r-lg` | buttons, cards, messages |
| Motion | `--ease` | all transitions |

- Font: `system-ui`. Times and durations use tabular digits: a `<time>` element or the `.tabular` class ([`src/styles/global.css`](src/styles/global.css)).
- Times are written `01:25,0` in the timeline, `3 min 12 s` for durations.

## Screens

```
┌──────────┬─────────────────────────┬───────────────────────────────────────┐
│ Sidebar  │ Source                  │ [Conversation] [Scénario vN] [Rendus] │
│          │ drop zone, then player  │                                       │
│ À traiter│ + editing timeline      │ content of the active tab             │
│ En cours │                         │                                       │
│ Terminés │                         │ composer (Conversation only)          │
└──────────┴─────────────────────────┴───────────────────────────────────────┘
```

- **Sidebar:** "Nouveau tutoriel", then the projects in three groups, by priority: "À traiter" (empty, context awaited, to review, preview ready, failed), "En cours" (upload, analysis, preview or final render running), "Terminés" (a final video and nothing pending). In each group, most recent activity first. Under each name, the state as plain grey text; only failures are red. Collapsible to icons, where groups become separators.
- **Source:** in an empty project, the drop zone "Ajouter l'enregistrement", the only place to add the recording, never to replace it. Upload progress and errors are shown here. Then the player and the timeline. When a render is played, a banner says which video is shown and the timeline is hidden.
- **Conversation:** the context prompt starts the analysis. The agent answers with traces and "Scénario vN créé" messages. Each comment creates a new version.
- **Scénario:** a bar with the version, "Modifications non enregistrées" when the draft differs, "Enregistrer la version" and "Approuver". Approval needs the latest saved version and its preview ready; a hint says what is missing. Then one card per step.
- **Rendus:** previews and final videos, each with its source version, state, duration and action ("Lire", "Télécharger").

## Components

| Component | Rules |
|---|---|
| Button | Three styles: filled (one main action per area), outlined (`secondary`), text (`link-button`). |
| Badge | Tinted background and colored label, no dot. In the sidebar, plain text. |
| Timeline | One segment per step, plum; the selected one filled, with two handles and their times. Gaps are hatched (cut). Proposed speech cuts are orange; accepted ones hatched. A playhead follows the player. Handles move by 0.1 s (arrows), 1 s (Shift + arrows); `role="slider"`. Steps keep their order, never overlap, last at least 1 s. |
| Step card | Number, title, text, interval, evidence (collapsed). Badge "Modifiée" with the old and new text. Warnings ("L'image et la voix se contredisent") never collapse. The selected card has a plum edge and visible fields. |
| Speech cut | Neutral "Couper" and "Garder la parole" buttons. Color only once decided. |
| Agent trace | One row per action: chevron, readable French name, duration, tokens in → out (`—` without a model call), state. Footer: total duration, model calls, tokens. No Stop button yet. |
| Render card | Thumbnail, title and state, progress bar while running, source version, action. |

## Code

- `src/components/`: reusable components, one folder or file each, with its `.module.css`. No API calls: everything comes through props.
- `src/screens/`: screens; they load data and assemble components.
- `src/api/`: calls to the API.
- Business rules that are not display, such as the project grouping, are pure functions in their own module, tested without React.
- Native elements first (`button`, `details`, `dialog`, `progress`). No component library.
- At most two or three animations, all disabled under `prefers-reduced-motion`.
