import { execFileSync } from 'node:child_process'
import { mkdirSync, rmSync } from 'node:fs'
import path from 'node:path'

// Reset Phase 1 data to the seed state so every run starts from the same test data.
export default async function globalSetup() {
  const root = path.resolve(__dirname, '..')
  const backend = path.join(root, 'backend')
  const py = process.env.PYTHON ?? (process.platform === 'win32'
    ? path.join(backend, '.venv', 'Scripts', 'python.exe')
    : 'python')
  const out = execFileSync(py, ['-m', 'app.seed', '--reset'], { cwd: backend, encoding: 'utf-8' })
  console.log(out.trim())
  const shots = path.join(root, 'reports', 'screenshots')
  rmSync(shots, { recursive: true, force: true })
  mkdirSync(shots, { recursive: true })
}
