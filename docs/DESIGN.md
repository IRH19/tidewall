# Design direction

First version, 2026-12-29, written before the first screen. Phase 6 extends it into the full design system.

**Main idea.** A control room for money in motion. The analyst sees where each payment was going and where it stopped.

**Signature: the payment path.** Every payment is drawn as a line from sender to receiver. A held payment stops at a closed gate and the rest of the line is dashed, because the money has not moved. A warned payment passes an open gate, because the customer chooses. The same drawing will grow into the money-flow graph in Phase 6. The decision is always written in words as well.

**Type.** Chakra Petch for headings: squared, tapered letters like panel lettering, from a Bangkok foundry. Atkinson Hyperlegible Next for everything else: it was made so that 0 and O, or 1, l and I, cannot be confused, which matters for account numbers. Both are under the SIL Open Font License and are self-hosted. Numbers use tabular figures.

**Size steps.** 28 for the page title, 16 for data, 14 for labels. Nothing smaller.

**Spacing.** Multiples of 4: 4, 8, 12, 16, 24, 40.

**Corners.** 2 px on controls, square everywhere else. Panels do not float, so there are no shadows and no cards.

**Colour.** Near-black, ultramarine and aqua, as set in `web/app/globals.css`. Aqua only means live or interactive. Risk has its own colours and always comes with a word and an icon.

**Motion.** One effect so far: a new row fades in over 200 ms to show what changed. It is off when the system asks for reduced motion.

**Not live.** When live updates stop, the page says so in the warning colour with an icon, because a quiet stale list is the most dangerous state it has.

**Sign-in.** Keycloak serves the page, using the same colours and fonts from `config/keycloak-theme`.

**Lines.** Only between rows, to keep the eye on one payment.
