import type { NextConfig } from 'next'
import os from 'os'
import path from 'path'

// Cap build parallelism so `next build` never saturates every core and freezes
// the machine. Keep it conservative on Windows to preserve editor responsiveness.
const buildCpus = Math.max(1, Math.min(2, (os.cpus()?.length ?? 4) - 2))

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Ensure login route can load pg/bcryptjs in the standalone Docker image (all platforms).
  serverExternalPackages: ['pg', 'bcryptjs'],
  outputFileTracingRoot: path.join(__dirname, '../../'),
  // These demo pages are client components that fetch live data in the browser;
  // their prerender is heavy (Recharts) and slow under bounded CPU. Give the
  // static-generation worker plenty of headroom so it never trips the default
  // 60s timeout and fails the build under resource contention.
  staticPageGenerationTimeout: 240,
  // 'standalone' is for Docker/production only — breaks `next dev` incremental compilation
  ...(process.env.NODE_ENV === 'production' ? { output: 'standalone' } : {}),
  // Bound CPU + memory during build to keep the host responsive (no full-machine freeze).
  experimental: {
    cpus: buildCpus,
    webpackMemoryOptimizations: true,
    workerThreads: false,
  },
  webpack: (config, { dev }) => {
    if (dev) {
      // Glob strings only — webpack rejects RegExp in an array.
      // Prevents Watchpack from walking up to C:\ and lstat-ing system files
      // (pagefile.sys, hiberfil.sys) which crashes the watcher on Windows.
      config.watchOptions = {
        ...config.watchOptions,
        ignored: ['**/node_modules/**', '**/.git/**', '**/.next/**'],
        poll: 1000,
      }
    }
    return config
  },
}

export default nextConfig
