export interface WikiModule {
  id: string;
  label: string;
}

export interface WikiChapter {
  sec: string;
  label: string;
  short: string;
}

export interface WikiGlossaryItem {
  id: string;
  term: string;
  en?: string;
  aliases?: string[];
  module: string;
  modules?: string[];
  definition: string;
  formula?: string;
  tip?: string;
  source?: string;
}

export declare const MODULES: WikiModule[];
export declare const MODULE_LABELS: Record<string, string>;
export declare const MODULE_HREFS: Record<string, string>;
export declare const CHAPTERS: WikiChapter[];
export declare const SECTION_ALIASES: Record<string, string>;
export declare const GLOSSARY: WikiGlossaryItem[];

export declare function moduleLabel(id: string): string;
export declare function normalizeQuery(value: unknown): string;
export declare function filterGlossary(
  query: unknown,
  moduleId?: string,
  glossary?: WikiGlossaryItem[],
): WikiGlossaryItem[];
export declare function resolveTermId(raw: unknown): string | null;
export declare function resolveSectionId(raw: unknown): string | null;
