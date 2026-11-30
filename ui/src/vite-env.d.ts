/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "api" (compose, `npm run dev`) or "snapshot" (the demo site): where the data comes from. */
  readonly VITE_DATA?: "api" | "snapshot";
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
