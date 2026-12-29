"""Dance Director. A small, local launcher for the dance-reframe skill."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import struct
import sys
import tempfile
import uuid
import venv

VERSION = '0.1.0-beta.5'
# Support unchanged project copies even when the installation receipt is absent.
PREVIOUS_SKILLS = {
    'd3c01c1a5b6960f80a9a45e5d6a2f6eb6f8e459f45dac7f8caf6798fd19af128',  # beta.3
    'ad5b03bcb98b70a8d2e719ae0297180d8aa53919305f401fb3cd65aec43ad476',  # beta.4
}

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / 'skills' / 'dance-reframe'
SCRIPTS = SKILL / 'scripts'
ENV = ROOT / '.venv'
MARKER = ENV / 'dance-director.txt'
PYTHON = ENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
LOCK = ROOT / 'requirements.txt'
TOOLS = {
    'probe': 'media_input', 'prepare': 'prepare', 'review': 'review', 'render': 'full',
    'preview': 'preview', 'audition': 'audition', 'compare': 'compare', 'replay': 'replay',
    'camera': 'camera', 'subject': 'subject', 'phrases': 'phrases',
}


def run(args, **kw):
    return sp.run([str(x) for x in args], check=True, **kw)


def verify():
    manifest = ROOT / 'SHA256SUMS'
    if not manifest.is_file():
        raise SystemExit('SHA256SUMS is included in the release ZIP. Use an unpacked release.')
    rows = manifest.read_text(encoding='utf-8').splitlines()
    required = {'director.py', 'requirements.txt', 'skills/dance-reframe/SKILL.md',
                'examples/plan.json', 'examples/source.mp4'}
    seen = set()
    for row in rows:
        expected, _, name = row.partition('  ')
        file = ROOT / name
        if (not name or name in seen or not file.is_file() or file.is_symlink()
                or not file.resolve().is_relative_to(ROOT)
                or file.relative_to(ROOT).as_posix() != name
                or hashlib.sha256(file.read_bytes()).hexdigest() != expected):
            raise SystemExit('Release file missing or changed: ' + name)
        seen.add(name)
    if not required <= seen:
        raise SystemExit('Incomplete release manifest')
    print(f'OK: {len(seen)} release files match SHA256SUMS.')


def managed():
    expected = hashlib.sha256(LOCK.read_bytes()).hexdigest()
    if not (PYTHON.is_file() and MARKER.is_file() and MARKER.read_text().strip() == expected):
        raise SystemExit('Run "python director.py setup" from the unpacked release first.')
    return PYTHON


def ffmpeg_check():
    missing = [n for n in ('ffmpeg', 'ffprobe') if not shutil.which(n)]
    if missing:
        raise SystemExit('Missing ' + ', '.join(missing) + '. Install FFmpeg and add its bin folder '
                         'to PATH or set DANCE_DIRECTOR_FFMPEG_DIR. See README.md.')
    for name in ('ffmpeg', 'ffprobe'):
        output = sp.check_output([name, '-version'], text=True, errors='replace')
        print(' '.join(output.splitlines()[0].split()[:3]), flush=True)
    def features(kind):
        return sp.check_output(['ffmpeg', '-hide_banner', kind], text=True, errors='replace').split()
    filters = features('-filters')
    if 'libx264' not in features('-encoders'):
        raise SystemExit('FFmpeg needs the libx264 encoder for preparing copies and previewing.')
    hdr = all(f in filters for f in ('zscale', 'tonemap'))
    print('HDR filters: ' + ('available' if hdr else 'unavailable. SDR still works.'))
    return hdr


def pip_environment(offline):
    """Keep the interpreter, installation destination and offline wheel source local."""
    keep = {'PIP_CACHE_DIR', 'PIP_NO_CACHE_DIR'}
    if not offline:
        keep.update({'PIP_INDEX_URL', 'PIP_EXTRA_INDEX_URL', 'PIP_NO_INDEX',
                     'PIP_RETRIES', 'PIP_DEFAULT_TIMEOUT', 'PIP_TIMEOUT',
                     'PIP_CERT', 'PIP_CLIENT_CERT', 'PIP_PROXY'})
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('PIP_')
           or k.upper() in keep}
    env['PIP_CONFIG_FILE'] = os.devnull
    if offline:
        env['PIP_NO_INDEX'] = '1'
    return env


def packages(py):
    run([py, '-I', '-B', '-c',
         'import av, cv2, numpy, scipy; from scipy.interpolate import PchipInterpolator; '
         'av.Codec("libx264", "w"); print("PyAV",av.__version__,"OpenCV",cv2.__version__,'
         '"NumPy",numpy.__version__,"SciPy",scipy.__version__)'])
    run([py, '-I', '-m', 'pip', '--disable-pip-version-check', 'check'],
        env=pip_environment(offline=True))


def install_packages(wheels):
    # A read timeout in the middle of a large binary can outlive pip's own retries.
    cmd = [PYTHON, '-I', '-m', 'pip', '--disable-pip-version-check', '--no-input',
           'install', '--only-binary=:all:', '--require-hashes', '-r', LOCK]
    if wheels is not None:
        if not wheels.is_dir():
            raise SystemExit('Expected a directory of compatible wheels.')
        run([*cmd, '--no-index', '--find-links', wheels.resolve()],
            env=pip_environment(offline=True))
        return
    env = pip_environment(offline=False)
    if 'PIP_TIMEOUT' not in env:
        env.setdefault('PIP_DEFAULT_TIMEOUT', '120')
    for attempt in (1, 2):
        transient = False
        with sp.Popen([str(x) for x in cmd], stdout=sp.PIPE, stderr=sp.STDOUT, env=env,
                      text=True, encoding='utf-8', errors='replace') as proc:
            for line in proc.stdout:
                print(line, end='', flush=True)
                transient |= any(word in line.lower() for word in
                                 ('timed out', 'readtimeout', 'connection reset', 'incomplete read'))
        if proc.returncode == 0:
            return
        if not transient or attempt == 2:
            raise SystemExit('Setup failed. Re-run setup or use --wheels with matching binaries. '
                             'See the installation notes in README.md.')
        print('Temporary download failure. Retrying once...', flush=True)


def setup(wheels):
    if (not (3, 11) <= sys.version_info[:2] <= (3, 13) or struct.calcsize('P') != 8
            or sys.version_info >= (3, 13) and 't' in getattr(sys, 'abiflags', '')):
        raise SystemExit('Use a 64-bit Python 3.11, 3.12 or 3.13 for the pinned binary packages.')
    ffmpeg_check()
    if wheels is not None and not wheels.is_dir():
        raise SystemExit('Expected a directory of compatible wheels.')
    if (ENV.is_symlink() or ENV.resolve() != ENV or MARKER.is_symlink()
            or ENV.exists() and not MARKER.is_file()):
        raise SystemExit('Refusing to change an unrelated .venv. Use a fresh release directory.')
    if not ENV.exists():
        ENV.mkdir()
        MARKER.write_text('pending\n', encoding='ascii')
    if not PYTHON.is_file():
        venv.EnvBuilder(with_pip=True).create(ENV)
    install_packages(wheels)
    packages(PYTHON)
    MARKER.write_text(hashlib.sha256(LOCK.read_bytes()).hexdigest() + '\n', encoding='ascii')
    print('Ready. Try "python director.py demo". No system Python packages were changed.')


def skill_files(folder, source=False):
    """Never follow a link while comparing or upgrading a project copy."""
    result = {}
    for path in sorted(folder.rglob('*')):
        if path.is_symlink() or path.resolve() != path.absolute():
            raise SystemExit('Linked skill file or directory. Nothing overwritten.')
        if path.is_file() and '__pycache__' not in path.relative_to(folder).parts:
            if not source or path.suffix in ('.py', '.md', '.yaml'):
                result[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def fingerprint(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def skill_state():
    target = ROOT / '.agents' / 'skills' / SKILL.name
    record = ROOT / '.agents' / 'dance-director-install.json'
    for p in (SKILL, target, target.parent, target.parent.parent, record):
        if p.is_symlink() or p.resolve() != p.absolute():
            raise SystemExit('Refusing to install through a link. Use a fresh release directory.')
    expected = skill_files(SKILL, source=True)
    if not {'SKILL.md', 'scripts/full.py'} <= expected.keys():
        raise SystemExit('Incomplete skill source. Use the complete release.')
    actual = skill_files(target) if target.is_dir() else None
    previous = {}
    if record.exists():
        if not record.is_file():
            raise SystemExit('Unexpected installation record. Nothing overwritten.')
        try:
            previous = json.loads(record.read_text(encoding='utf-8'))
        except ValueError as exc:
            raise SystemExit('Unreadable installation record. Nothing overwritten.') from exc
        if (not isinstance(previous, dict) or set(previous) != {'version', 'sha256'}
                or not isinstance(previous['version'], str) or not isinstance(previous['sha256'], str)
                or len(previous['sha256']) != 64):
            raise SystemExit('Unexpected installation record. Nothing overwritten.')
    if target.exists() and actual is None:
        raise SystemExit('Skill path is not a directory. Nothing overwritten.')
    current = fingerprint(actual) if actual is not None else None
    if actual is None:
        status = 'not installed'
    elif actual == expected:
        status = 'current'
    elif current in PREVIOUS_SKILLS or current == previous.get('sha256'):
        status = 'update available'
    else:
        status = 'modified or unknown'
    return target, record, expected, current, status


def status():
    target, _, expected, current, state = skill_state()
    print('Dance Director', VERSION, '| source', fingerprint(expected))
    print('Project skill:', state, '|', current or '-', '|', target)
    if state == 'update available':
        print('Run python director.py install --update after setup.')
    if state != 'current':
        raise SystemExit(1)


def install(update=False):
    managed()
    target, record, expected, current, state = skill_state()
    if state == 'current':
        print('Local skill already matches the release.')
        return
    if state == 'modified or unknown':
        raise SystemExit('Local edits or unknown skill. Nothing overwritten. Compare in a fresh folder.')
    if state == 'update available' and not update:
        raise SystemExit('Older project skill. Nothing overwritten. Run install --update to back it up first.')
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    with tempfile.TemporaryDirectory(prefix='stage-', dir=record.parent) as tmp:
        stage = Path(tmp) / SKILL.name
        for name in expected:
            out = stage / name
            out.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(SKILL / name, out)
        if skill_files(stage) != expected:
            raise SystemExit('Skill source changed. Nothing overwritten.')
        receipt = Path(tmp) / 'install.json'
        receipt.write_text(json.dumps(dict(version=VERSION, sha256=fingerprint(expected))),
                           encoding='utf-8')
        if current is not None:
            if fingerprint(skill_files(target)) != current:
                raise SystemExit('Project copy changed. Nothing overwritten.')
            backup = record.parent / ('dance-reframe-backup-' + uuid.uuid4().hex)
            target.rename(backup)
        try:
            stage.rename(target)
        except OSError:
            if backup is not None and not target.exists():
                backup.rename(target)
            raise
        receipt.replace(record)
    if backup is not None:
        print('Previous skill preserved at', backup)
    print('Installed in .agents/skills/dance-reframe for this checkout. Open this folder in Codex.')


def call(tool, argv):
    # Probe needs only the standard library and ffprobe.
    executable = sys.executable if tool == 'probe' else managed()
    run([executable, '-B', SCRIPTS / (TOOLS[tool] + '.py'), *argv])


def demo(out):
    if out.exists():
        raise SystemExit('Use a new demo output directory. Example: python director.py demo my-test')
    managed()
    src, plan = ROOT / 'examples' / 'source.mp4', ROOT / 'examples' / 'plan.json'
    out.mkdir(parents=True)
    call('review', [src, plan, out / 'review', '--proof', '--for-render'])
    call('render', [src, plan, out / 'render'])
    call('replay', [src, out / 'replay', plan, '--cut', out / 'render' / '运镜.mp4',
                    '--at', '2.5', '5.75', '9.5'])
    print('Open', out / 'render' / '运镜.mp4')
    print('Source / planned / decoded frames:', out / 'replay')


def main():
    # The parent may have started before PYTHONUTF8 was set (redirected Windows logs).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    os.environ['PYTHONIOENCODING'] = 'utf-8'
    if os.environ.get('DANCE_DIRECTOR_FFMPEG_DIR'):
        here = Path(os.environ['DANCE_DIRECTOR_FFMPEG_DIR']).expanduser().resolve(strict=True)
        os.environ['PATH'] = str(here) + os.pathsep + os.environ.get('PATH', '')
    os.environ['PYTHONUTF8'] = '1'
    os.environ['PYTHONNOUSERSITE'] = '1'
    os.environ.pop('PYTHONPATH', None)
    os.environ.pop('PYTHONHOME', None)
    if len(sys.argv) > 1 and sys.argv[1] in TOOLS:
        call(sys.argv[1], sys.argv[2:])
        return
    cli = argparse.ArgumentParser(description=__doc__,
        epilog='For media commands: python director.py <command> --help. Commands: ' + ', '.join(TOOLS))
    cli.add_argument('--version', action='version', version=VERSION)
    sub = cli.add_subparsers(dest='action', required=True)
    boot = sub.add_parser('setup', help='Create a private Python environment for this checkout')
    boot.add_argument('--wheels', type=Path, help='Offline directory of binary wheels')
    sub.add_parser('verify', help='Compare the release files against SHA256SUMS')
    sub.add_parser('doctor', help='Check packages, libx264 and the HDR filters')
    sub.add_parser('status', help='Compare CLI source and project skill without changing files')
    installer = sub.add_parser('install', help='Install the skill only in this checkout')
    installer.add_argument('--update', action='store_true', help='Back up and replace a known unmodified copy')
    sample = sub.add_parser('demo', help='Review and render the original example')
    sample.add_argument('output', nargs='?', type=Path, default=ROOT / 'demo-output')
    sub.add_parser('test', help='Run the public regression suite with temporary inputs')
    args = cli.parse_args()
    if args.action == 'setup':
        setup(args.wheels)
    elif args.action == 'verify':
        verify()
    elif args.action == 'doctor':
        ffmpeg_check()
        packages(managed())
    elif args.action == 'install':
        install(args.update)
    elif args.action == 'status':
        status()
    elif args.action == 'demo':
        demo(args.output)
    elif args.action == 'test':
        run([managed(), '-B', '-m', 'unittest', 'discover', '-v', '-s', ROOT/'tests'])


if __name__ == '__main__':
    try:
        main()
    except sp.CalledProcessError as exc:
        sys.exit(exc.returncode)
    except OSError as exc:
        sys.exit(f'{exc}. Run "python director.py doctor" and check tool availability.')

