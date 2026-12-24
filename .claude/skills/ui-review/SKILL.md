---
name: ui-review
description: Review a Document Copilot screen against the rules in docs/plans/chat.md, with Playwright screenshots at 1024, 1280 and 1440px. Use after building or changing any screen, and before showing the user.
---

# UI review for Document Copilot

Adapted from the user's Study Helper prototype. The project's own rules come first. The other design skills add craft, but never override them.

## 1. Load the rules

1. `docs/plans/chat.md`: the four rules, what the backend sends, and how it looks in the browser
2. `frontend/CLAUDE.md`
3. `frontend/src/index.css`, for the colours and fonts

## 2. Capture

Open the screen with Playwright at 1024, 1280 and 1440px wide, in every state that it has. Take a screenshot of each, and keep them out of the repo. Read the console: any error is a must-fix.

## 3. Check

- [ ] **No unchecked text:** until the answer is there, only progress is shown.
- [ ] **Every citation leads to its passage:** the number, the preview, the list of sources and the panel all show the same source.
- [ ] **The passage is the filing's own text,** with company, filing, date, page and SEC link.
- [ ] **An `AssistantError` is shown word for word.**
- [ ] **Progress is a list of steps** where the answer will appear, without a spinner or fake typing.
- [ ] **Amber only marks the open source,** never a button, a warning or decoration.
- [ ] **Hierarchy comes from type and space,** not from a card around every block.
- [ ] **Every empty or failed state says what to do next.**
- [ ] **Quality floor:** text contrast at least 4.5 to 1, visible focus, everything reachable with the keyboard, names for screen readers, no sideways scrolling (wide tables scroll inside the answer), motion only after an action and off with reduced motion.
- [ ] **Words:** plain verbs, sentence case, the same name for the same thing everywhere.

There is no phone layout, so do not check or build one.

## 4. Report and fix

Make a table of what is good, what must be fixed, and what is optional. Fix everything that must be fixed, capture once more, and stop. One round, not a loop.
