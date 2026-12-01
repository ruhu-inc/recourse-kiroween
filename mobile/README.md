# Recourse for iOS and Android

The native app, built with React Native and Expo (SDK 58), in the same
repository as the web app and API. Plan and decisions:
`.kiro/drafts/mobile-app.md` (D52 once recorded).

## What it shares

- `packages/core`: the API client, its types and the logic both apps use
  (timeline wording, fact checks, memory labels, notifications, sources,
  routes). Change wording there and both apps follow.
- `packages/tokens`: the design tokens, generated from
  `frontend/src/design/tokens.css`.

No npm workspaces: Metro (`metro.config.js`), TypeScript (`tsconfig.json`
paths) and Jest (`moduleDirectories`) read `../packages` directly. Keep the
shared packages free of their own dependencies.

## Set up

```bash
cp .env.example .env.local   # API base URL and Clerk publishable key
npm install
npm run ios                  # or: npm run android (builds a development app)
```

Sign-in needs two settings outside this folder:

- Clerk: turn on the Native API for the instance (Clerk dashboard, Native
  applications).
- API: `CLERK_ALLOW_NATIVE_SESSIONS=true`, because native session tokens carry
  no `azp` claim.

## Checks

```bash
npm run typecheck
npm test
```

## Privacy rules on the device

- Server data stays in memory (TanStack Query, never persisted) and is cleared
  on sign-out. Clerk's session token is in the Keychain or Keystore.
- Links, routes and notifications carry opaque ids only, never content.
- Android backups are off (`allowBackup: false`).

## Not in Phase 1

Documents and uploads (Phase 2), lawyers and consent (Phase 3), push and
universal links (Phase 4), account deletion and store release (Phase 5).
Links to those parts of Recourse open a "Not in the App Yet" screen.
