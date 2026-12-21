#!/usr/bin/env python3
"""Run Cupola's headless rules-engine tests with macOS jsc (no Node needed).

Copies the ENGINE section (between /*@@ENGINE-BEGIN@@*/ and /*@@ENGINE-END@@*/) out of src/cupola.src.html,
puts the saved-game fixtures (tests/fixtures/*.json, as FIXTURES) in front of it and tests/engine_test.js after it,
and runs the lot. Passes only when jsc exits cleanly and prints ENGINE TESTS PASSED.

    python3 tests/run_engine.py            # normal run (a few seconds)
    python3 tests/run_engine.py --soak 10  # ten times as many games
"""
import argparse, glob, json, os, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src', 'cupola.src.html')
TESTS = os.path.join(ROOT, 'tests', 'engine_test.js')
JSC = '/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc'


def section(src, name):
    begin, end = '/*@@%s-BEGIN@@*/' % name, '/*@@%s-END@@*/' % name
    if src.count(begin) != 1 or src.count(end) != 1:
        sys.exit('ENGINE TESTS FAILED: expected exactly one %s and one %s in %s' % (begin, end, SRC))
    a, b = src.index(begin) + len(begin), src.index(end)
    if b < a:
        sys.exit('ENGINE TESTS FAILED: %s comes before %s' % (end, begin))
    return src[a:b], src.count('\n', 0, a) + 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--soak', type=int, default=1, help='multiply the number of games played (default 1)')
    args = ap.parse_args()
    if not os.path.exists(JSC):
        sys.exit('ENGINE TESTS FAILED: jsc not found at ' + JSC)

    with open(SRC, encoding='utf-8') as f:
        engine, engine_line = section(f.read(), 'ENGINE')
    fixtures = {}
    for path in sorted(glob.glob(os.path.join(ROOT, 'tests', 'fixtures', '*.json'))):
        with open(path, encoding='utf-8') as f:
            fixtures[os.path.splitext(os.path.basename(path))[0]] = json.load(f)
    with open(TESTS, encoding='utf-8') as f:
        tests = f.read()

    prelude = 'var FIXTURES = %s;\nvar SOAK_ARG = %d;\n' % (json.dumps(fixtures), max(1, args.soak))
    code = prelude + engine + '\n' + tests
    test_line = prelude.count('\n') + engine.count('\n') + 2   # line of engine_test.js line 1 in the temp file

    fd, path = tempfile.mkstemp(prefix='cupola-engine-', suffix='.js')
    t0 = time.time()
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(code)
        try:
            r = subprocess.run([JSC, path], capture_output=True, text=True, encoding='utf-8', timeout=600)
        except subprocess.TimeoutExpired:
            print('ENGINE TESTS FAILED (jsc timed out)')
            return 1
    finally:
        os.unlink(path)

    out = r.stdout
    print(out if len(out) < 20000 else '...\n' + out[-20000:], end='')
    if r.stderr.strip():
        print(r.stderr[-4000:], file=sys.stderr)
    passed = r.returncode == 0 and 'ENGINE TESTS PASSED' in out and 'ENGINE TESTS FAILED' not in out
    if not passed:
        if 'ENGINE TESTS' not in out:
            print('ENGINE TESTS FAILED (jsc exited %d before the summary line)' % r.returncode)
        print('(line numbers above are in the temp file: engine line 1 = src/cupola.src.html line %d, '
              'engine_test.js line 1 = temp line %d)' % (engine_line, test_line))
    print('run_engine.py: %.1f s' % (time.time() - t0))
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
