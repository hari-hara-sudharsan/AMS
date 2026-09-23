/**
 * Playground run phases and the built-in-agent sentinel.
 */

export type RunPhase = 'idle' | 'running-unopt' | 'done-unopt' | 'running-opt' | 'done-opt';

export const BUILTIN_ID = '__builtin__';
