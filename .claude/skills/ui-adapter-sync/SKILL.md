---
name: ui-adapter-sync
description: "Develop or synchronize Self-Controlled frontend pages and UI adapters across Ant Design Vue, Element Plus, Naive UI, and TDesign. Use when adding adapter components, shared forms/tables, themes, or cross-UI business pages. Do not use for backend APIs, database changes, or a single app's isolated visual copy change."
---

# UI Adapter Sync

## Goal

Preserve one business contract across four UI implementations while containing library-specific details inside each app adapter and provider layer.

## Read First

- `frontend/CLAUDE.md`
- target app `src/main.ts`, `src/bootstrap.ts`, `src/app.vue`
- target app `src/adapter/`
- corresponding adapter in at least one other UI app
- related packages under `packages/@core/ui-kit` and `packages/effects/common-ui`

## Workflow

1. Classify the change: shared abstraction, adapter mapping, provider/theme, or app-private page.
2. Define the UI-independent component/form/table contract first.
3. Add shared code only when behavior is stable and used by multiple apps.
4. Implement each concrete UI mapping, including model prop, events, slots, validation, loading, disabled, message and modal service behavior.
5. Check route/access integration and locale keys.
6. Run type checks and runtime smoke tests for affected apps.

## Required Smoke Cases

- form initial value, validation, reset and submit;
- modal/drawer open, close and async confirmation;
- table empty/loading/error/pagination states;
- menu and `v-access` behavior;
- light/dark theme and locale switching.

## Guardrails

- Shared packages must not import a concrete UI library.
- Do not assume component prop/event parity between libraries.
- Keep async component wrappers and function-style services both covered.
- Do not copy entire app trees when a smaller adapter change is sufficient.

## Evidence

Run affected workspace typecheck/build and record which UI apps received runtime smoke coverage. Unchecked UI variants remain an explicit gap.
