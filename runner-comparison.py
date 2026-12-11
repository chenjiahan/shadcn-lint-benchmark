"""Run from the directory containing the pinned lib/ and build-cases/ checkouts."""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

root = Path.cwd()
out = root / 'measurements'
out.mkdir(exist_ok=True)
suite = sys.argv[1]
env = {**os.environ, 'CI': 'true', 'FORCE_COLOR': '0', 'NODE_DISABLE_COMPILE_CACHE': '1'}
host = json.loads(subprocess.check_output(['node', '-e', """
const os = require('node:os');
console.log(JSON.stringify({os: os.platform(), arch: os.arch(), release: os.release(),
  cpu: os.cpus()[0].model, logical: os.cpus().length, available: os.availableParallelism(),
  memory: os.totalmem(), node: process.version}))
"""]))
host['image'] = os.environ.get('ImageVersion')
host['runner'] = os.environ.get('RUNNER_NAME')
workspace = root / ('lib' if suite == 'library' else 'build-cases')
commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=workspace, text=True).strip()
data = {'host': host, 'commit': commit, 'samples': []}

def run(name, directory, arguments, round_number):
    start = time.perf_counter()
    result = subprocess.run(arguments, cwd=directory, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors='replace')
    seconds = time.perf_counter() - start
    log = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', result.stdout)
    (out / f'{name}-{round_number}.log').write_text(log)
    evidence = [s.strip() for s in log.splitlines() if re.search(r'Test Files|Tests\s|Duration|files checked|Linted|errors?,|[Bb]uild time|[Cc]ompiled|cache.*restored', s)]
    data['samples'].append(dict(case=name, round=round_number, seconds=seconds, code=result.returncode,
                                command=arguments, evidence=evidence[-12:]))
    (out / f'{suite}.json').write_text(json.dumps(data, indent=2))
    print(f'{name} round={round_number} {seconds:.3f}s exit={result.returncode}', flush=True)
    if result.returncode:
        print(log[-3500:], flush=True)
        raise RuntimeError(f'{name} failed')

def build_pair(case, round_number):
    directory = workspace / 'cases' / case
    cache = Path('node_modules/.cache')
    for path in [workspace / cache, directory / cache, directory / 'dist']:
        if path.is_dir():
            shutil.rmtree(path)
    command = [str(workspace / 'node_modules/.bin/rsbuild'), 'build']
    run(case + '-cold', directory, command, round_number)
    run(case + '-warm', directory, command, round_number)

def library_cases():
    core = workspace / 'packages/core'
    return [
        ('rslib-core', core, ['./node_modules/.bin/rslib']),
        ('rslint', workspace, ['./node_modules/.bin/rs', 'lint', '--type-check']),
        ('rstest-file', workspace, ['./node_modules/.bin/rstest', 'run', '--project', 'unit', 'helper.test.ts']),
        ('rstest-unit', workspace, ['./node_modules/.bin/rstest', 'run', '--project', 'unit*']),
        ('rstest-two', workspace, ['./node_modules/.bin/rstest', 'run', '--project', 'unit*', '--pool.maxWorkers', '2']),
    ]

for index in range(6):
    if suite == 'library':
        cases = library_cases()
        offset = index % len(cases)
        for item in cases[offset:] + cases[:offset]:
            run(*item, index)
    else:
        cases = ['react-1k', 'react-10k']
        for case in (cases if index % 2 == 0 else cases[::-1]):
            build_pair(case, index)
