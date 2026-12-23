import { execFileSync } from 'node:child_process'
import { mkdirSync, rmSync } from 'node:fs'
import path from 'node:path'

const root = path.resolve(__dirname, '..')
const backend = path.join(root, 'backend')
const py = process.env.PYTHON ?? (process.platform === 'win32'
  ? path.join(backend, '.venv', 'Scripts', 'python.exe')
  : 'python')

/** Run one SQL statement against the test database as the migration role (test set-up only). */
export function configSql(statement: string) {
  const script = 'import sys\nfrom sqlalchemy import create_engine, text\nfrom app.config import settings\n' +
    'with create_engine(settings.migration_database_url).begin() as c:\n    c.execute(text(sys.argv[1]))\n'
  execFileSync(py, ['-c', script, statement], { cwd: backend, encoding: 'utf-8' })
}

// Reset Phase 1 data to the seed state so every run starts from the same test data.
export default async function globalSetup() {
  const out = execFileSync(py, ['-m', 'app.seed', '--reset'], { cwd: backend, encoding: 'utf-8' })
  console.log(out.trim())
  // CR-6: the seed books the whole villa only; most suites book single rooms, so let rooms separately for the run.
  // 13-cr-dec04.spec.ts switches it off (and back on) to test whole-villa mode.
  configSql('UPDATE resort_app.resort_configuration SET rooms_bookable_separately = TRUE')
  const shots = path.join(root, 'reports', 'screenshots')
  rmSync(shots, { recursive: true, force: true })
  mkdirSync(shots, { recursive: true })
}
