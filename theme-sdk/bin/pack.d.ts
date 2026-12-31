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
 *
 * Leaves out hidden files, zips next to theme.json (usually earlier results) and the paths
 * in `exclude`.
 */
export function packTheme(
  folder: string,
  options?: { exclude?: string[] },
): {
  manifest: Manifest;
  zip: Uint8Array;
  sha256: string;
  warnings: string[];
};
