/** Diff loader, filter, and diff-line-set builder. */

import { promises as fs } from "node:fs";
import * as path from "node:path";
import { getPullRequestDiff } from "./github.ts";

export const MAX_DIFF_CHARS = 200_000;
export const MAX_PR_LINES = 100_000;

// Files we never want the agent reviewing — lockfiles, binaries, generated
// artifacts, runtime data volumes, and docs (cause hallucinations: the agent
// reads docs as findings instead of code).
const EXCLUDE_PATTERNS: RegExp[] = [
  // Lockfiles
  /(^|\/)package-lock\.json$/,
  /(^|\/)pnpm-lock\.yaml$/,
  /(^|\/)yarn\.lock$/,
  /(^|\/)Pipfile\.lock$/,
  /(^|\/)poetry\.lock$/,
  /(^|\/)Cargo\.lock$/,
  /(^|\/)go\.sum$/,
  /(^|\/)uv\.lock$/,
  // Binaries / images / fonts / archives
  /\.(png|jpg|jpeg|gif|webp|svg|ico|bmp|tiff)$/i,
  /\.(woff2?|ttf|otf|eot)$/i,
  /\.(mp3|mp4|webm|ogg|wav|mov)$/i,
  /\.(zip|tar|gz|bz2|7z|rar)$/i,
  /\.(npy|bin|parquet|pdf)$/i,
  // Python / Node / Astro build artifacts
  /(^|\/)node_modules\//,
  /(^|\/)\.venv\//, /(^|\/)venv\//, /(^|\/)__pycache__\//,
  /(^|\/)\.pytest_cache\//, /(^|\/)\.ruff_cache\//,
  /(^|\/)dist\//, /(^|\/)build\//, /(^|\/)\.next\//, /(^|\/)\.astro\//,
  // gb-sage-specific runtime directories — ALL gitignored, but if they
  // accidentally get committed, we want the reviewer to ignore them.
  /(^|\/)data\/qdrant\//,        // Qdrant volume mount
  /(^|\/)data\/(prometheus|loki|tempo|grafana)\//,  // LGTM stack volumes
  /(^|\/)pending\//,             // newsletter agent review queue
  /(^|\/)secrets\//,             // OAuth credentials/tokens
  // Minified bundles
  /\.min\.(js|css)$/,
  // Markdown — docs cause hallucinations (the LLM reads docs as code findings)
  /\.md$/i,
  /(^|\/)docs\//i,
];

function isExcluded(filename: string): boolean {
  return EXCLUDE_PATTERNS.some((re) => re.test(filename));
}

export interface LoadedDiff {
  diff: string;
  truncated: boolean;
  filesIncluded: number;
  filesExcluded: number;
  totalLines: number;
}

/**
 * Fetch the raw diff, drop excluded files block-by-block, cap at
 * MAX_DIFF_CHARS. Returns the filtered diff and metadata.
 */
export async function loadDiff(
  owner: string,
  repo: string,
  n: number,
): Promise<LoadedDiff> {
  const raw = await getPullRequestDiff(owner, repo, n);

  // Split on `diff --git ...` boundaries while keeping the boundary line.
  const blocks: string[] = [];
  const lines = raw.split("\n");
  let current: string[] = [];
  for (const line of lines) {
    if (line.startsWith("diff --git ")) {
      if (current.length) blocks.push(current.join("\n"));
      current = [line];
    } else {
      current.push(line);
    }
  }
  if (current.length) blocks.push(current.join("\n"));

  let filesIncluded = 0;
  let filesExcluded = 0;
  const kept: string[] = [];

  for (const block of blocks) {
    const m = block.match(/^diff --git a\/(.+?) b\/(.+?)$/m);
    if (!m) continue;
    const filename = m[2]; // NEW path
    if (isExcluded(filename)) {
      filesExcluded++;
      continue;
    }
    filesIncluded++;
    kept.push(block);
  }

  let diff = kept.join("\n");
  let truncated = false;
  if (diff.length > MAX_DIFF_CHARS) {
    diff = diff.slice(0, MAX_DIFF_CHARS);
    truncated = true;
  }

  const totalLines = diff.split("\n").length;
  return { diff, truncated, filesIncluded, filesExcluded, totalLines };
}

export async function loadContextFile(filename: string): Promise<string> {
  const root = process.cwd();
  const p = path.join(root, ".github", "ai-review", filename);
  return await fs.readFile(p, "utf8");
}

/**
 * Parse a unified diff and return only the NEW-side text — every `+`
 * line and every context (` `) line, with the prefix stripped. Removed
 * (`-`) lines and diff metadata are excluded.
 *
 * Use this (NOT the raw diff) when verifying that a finding's quoted
 * snippet exists in the post-change code. Quoting a removed line and
 * claiming it as current state is the most common LLM diff-reading
 * mistake; this function makes it impossible to ground that quote.
 */
export function buildNewSideText(diff: string): string {
  const parts: string[] = [];
  for (const line of diff.split("\n")) {
    if (
      line.startsWith("+++") ||
      line.startsWith("---") ||
      line.startsWith("@@") ||
      line.startsWith("diff --git") ||
      line.startsWith("index ") ||
      line.startsWith("\\")
    ) continue;
    if (line.startsWith("+")) parts.push(line.slice(1));
    else if (line.startsWith(" ")) parts.push(line.slice(1));
    // `-` lines (removed) are intentionally skipped.
  }
  return parts.join("\n");
}

/**
 * Parse a unified diff and return the set of (file, NEW-side line) pairs
 * that GitHub will accept as inline-comment targets — added lines (+) and
 * unchanged context lines (space). Used to filter hallucinated comment
 * targets before posting; otherwise GitHub rejects the WHOLE review with
 * 422 on the first invalid line.
 */
export function buildDiffLineSet(diff: string): Set<string> {
  const set = new Set<string>();
  const lines = diff.split("\n");
  let currentFile: string | null = null;
  let newLine = 0;
  let inHunk = false;

  for (const line of lines) {
    const fileMatch = line.match(/^\+\+\+ b\/(.+)$/);
    if (fileMatch) {
      currentFile = fileMatch[1];
      inHunk = false;
      continue;
    }
    const hunkMatch = line.match(/^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
    if (hunkMatch) {
      newLine = Number(hunkMatch[1]);
      inHunk = true;
      continue;
    }
    if (!inHunk || !currentFile) continue;

    if (line.startsWith("+") && !line.startsWith("+++")) {
      set.add(`${currentFile}:${newLine}`);
      newLine++;
    } else if (line.startsWith("-") && !line.startsWith("---")) {
      // OLD-side only; don't advance newLine
    } else if (line.startsWith(" ")) {
      // context line — addressable
      set.add(`${currentFile}:${newLine}`);
      newLine++;
    } else if (line.startsWith("\\")) {
      // "\ No newline at end of file" — skip
    }
  }
  return set;
}
