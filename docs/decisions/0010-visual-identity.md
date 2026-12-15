# 0010 — Visual identity and interface structure

- Date: 2026-12-05
- Status: proposed

## Context

The frontend had a single screen, a chat to upload the recording ([`Chat.tsx`](../../frontend/src/Chat.tsx)), with its styles in one global file. The next screens are the analysis, the review of the scenario and the renders ([0002](0002-scenario-and-rendering.md)). They need a shared look and shared components, decided before they are written. The users are teachers who want to correct a scenario quickly, on a computer.

The reference is the static mockup [`docs/design/mockup.html`](../design/mockup.html); the rules are in [`frontend/DESIGN.md`](../../frontend/DESIGN.md).

## Decision

- **Tone:** sober and institutional. The care goes into hierarchy and states (running, failed, approved), not decoration. The CentraleSupélec plum is the only action color; the system font is kept, with tabular digits for times.
- **Tokens:** colors, spacing, radii and motion are CSS variables in [`frontend/src/styles/tokens.css`](../../frontend/src/styles/tokens.css), with a light and a dark theme through `light-dark()`. States get `--success`, `--warning` and `--danger`; a color is never the only sign of a state, it always comes with a label.
- **Structure, after NotebookLM:** a sidebar of projects, then one screen per project. On the left, the source: the recording, always visible, and an editing timeline. On the right, three tabs: Conversation (context prompt, agent trace, comments that create versions), Scenario (step cards and the approval flow) and Renders (previews and final videos). An earlier design made the conversation tell the whole project, upload included; it was dropped because the conversation is about the recording, not about its upload.
- **Sidebar:** projects grouped by what they need from the user: "À traiter", "En cours", "Terminés", by that priority, most recent activity first. The project's state comes from the API; the grouping is a pure function outside the components.
- **Recording:** added by drag and drop, only in an empty project. Once sent, the interface offers no way to replace it, since a project has exactly one recording.
- **Timeline:** built in-house with pointer events and `role="slider"`, without a library. Steps keep their chronological order, never overlap, last at least 1 s and stay within the recording; handles move by 0.1 s, also with the keyboard. The backend still checks each version. Two "start here / end here" buttons were considered and rejected: a timeline shows at a glance what is kept and what is cut.
- **Speech cuts:** proposed cuts get neutral "Couper" and "Garder la parole" buttons, and color only once decided. A green "accept" would push the one action that removes speech, which [0002](0002-scenario-and-rendering.md) keeps opt-in.
- **Agent trace:** a list of actions with readable French names, duration, input and output tokens, state and details, after the "Tool Calls" pattern of React Bits Pro. Its code is not used: the repository is public and the licence forbids publishing it. The pattern is rebuilt with our tokens. No Stop button until the backend can cancel a job.
- **AI consumption:** tokens and model calls, not euros, since the model runs on the school's infrastructure ([0004](0004-agent-and-model.md)). The interface shows them now; collecting them is separate work.
- **Styling technique:** one CSS Module per component, next to it, plus the global tokens. Tailwind was not chosen (new syntax and dependency); a single global file would let class names collide as screens are added.
- **No component library:** native elements (`button`, `dialog`, `details`, `progress`, `input type="file"`), accessible by default. At most two or three micro-interactions, disabled by `prefers-reduced-motion`.
- **Code layout:** `src/components/` (no API calls, everything through props), `src/screens/` (data and assembly), `src/api/`. Same idea as the backend rule that routes go through services.
- **Scope:** computers from about 1024 px wide; below that the columns stack without special care. No mobile version.

## Update, 2026-12-13: proposed, to confirm with the team

The pilot's interface departs from the decision above on three points:

- **Component library:** Astryx (`@astryxdesign/core`, Meta, open source) provides the steppers, trees, file inputs and forms. They are accessible by default and would otherwise be ours to write and test. Its theme takes our tokens.
- **Structure:** one screen at a time (create, progress, review, result), each with one main action, instead of a sidebar and three tabs. The first version showed too much at once.
- **Cost:** estimated in dollars, since the pilot calls OpenAI ([0011](0011-terra-pilot.md)) and not the school's infrastructure.

The tone, the tokens, the timeline and the rules about states still apply. The mockup shows the earlier structure.

## Consequences

- `Chat.tsx` must be split: its upload messages and progress bar move to the source column. That refactoring is a separate change.
- Testing pure modules such as the project grouping needs a unit test runner (Vitest is the natural choice with Vite). It is a new dependency, to decide when the first such module is written.
- The token counts need the agent to report each model response's usage, the worker to store it and the API to expose it.
- The mockup is static: it fixes the look, not the behavior. Changes to the look are made in the mockup and the tokens first, then in the components.
- A manual theme choice would need the `<picture>` logo to follow it, since its media query follows the system, not `color-scheme`.
