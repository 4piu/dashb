export type Manifest = {
  apiVersion: number;
  id: string;
  name: string;
  version: string;
  metrics: { required?: string[]; optional?: string[] };
  entry?: string;
  description?: string;
  author?: string;
  homepage?: string;
  preview?: string;
};

/** Throws if a parsed theme.json breaks the rules. */
export function checkManifest(manifest: unknown): asserts manifest is Manifest;

/**
 * Check and zip a theme folder. The same files always give the same bytes. Throws if
 * Dashb would refuse the theme.
 */
export function packTheme(folder: string): {
  manifest: Manifest;
  zip: Uint8Array;
  sha256: string;
  warnings: string[];
};
