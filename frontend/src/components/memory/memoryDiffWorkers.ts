import type { WorkerInitializationRenderOptions, WorkerPoolOptions } from '@pierre/diffs/worker'
import DiffWorker from '@pierre/diffs/worker/worker.js?worker'

// One shared pool configuration for all Memory diff surfaces.
export const MEMORY_DIFF_WORKER_POOL_OPTIONS: WorkerPoolOptions = {
  workerFactory: () => new DiffWorker(),
  poolSize: 1,
}
export const MEMORY_DIFF_HIGHLIGHTER_OPTIONS: WorkerInitializationRenderOptions = {
  langs: ['markdown'],
  lineDiffType: 'word-alt',
}
