"""Step 9: assemble a publishable release folder (code, prompts, public dashboard), with no ecoinvent data.

Usage: python 13_export_release.py [target folder]   (default: ../ecoinvent-eol-classification)

Copies:  eol_classification/*.py, dashboard_template.html, prompts/
         release_files/README.md, .gitignore, requirements.txt -> folder root
         public/dashboard_public.html -> docs/index.html (run 12_public_dashboard.py first)
Then checks the folder: only whitelisted file types, no UUIDs, no personal paths; fails otherwise.
"""
import re
import shutil
import sys
from pathlib import Path

from config import HERE, ROOT

MARKER = '.eol_release'
ALLOWED_EXT = {'.py', '.md', '.txt', '.html', ''}
# the patterns are split so that this file does not match itself
PERSONAL = [re.compile(p, re.I) for p in (r'[A-Z]:[\\/]' + r'Users[\\/]', r'/ho' + r'me/\w+', r'ana' + r'conda',
                                          r'[\w.]+@' + r'\w+\.\w+')]
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


def main():
    dst = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / 'ecoinvent-eol-classification'
    if dst.exists():
        if not (dst / MARKER).exists():
            raise SystemExit(f'{dst} exists and was not made by this script: refusing to overwrite it')
        shutil.rmtree(dst)
    pub = HERE / 'public' / 'dashboard_public.html'
    if not pub.exists():
        raise SystemExit('run 12_public_dashboard.py first')
    (dst / 'eol_classification' / 'prompts').mkdir(parents=True)
    (dst / 'docs').mkdir()
    for f in sorted(HERE.glob('*.py')):
        shutil.copy2(f, dst / 'eol_classification' / f.name)
    shutil.copy2(HERE / 'dashboard_template.html', dst / 'eol_classification')
    for f in (HERE / 'prompts').glob('*.md'):
        shutil.copy2(f, dst / 'eol_classification' / 'prompts' / f.name)
    for f in (HERE / 'release_files').iterdir():
        shutil.copy2(f, dst / f.name)
    shutil.copy2(pub, dst / 'docs' / 'index.html')
    (dst / MARKER).write_text('made by 13_export_release.py; safe to delete\n', encoding='utf-8')

    problems = []
    for f in dst.rglob('*'):
        if not f.is_file() or f.name == MARKER:
            continue
        if f.suffix.lower() not in ALLOWED_EXT and f.name not in ('.gitignore',):
            problems.append(f'unexpected file type: {f.relative_to(dst)}')
            continue
        text = f.read_text(encoding='utf-8', errors='ignore')
        if UUID.search(text):
            problems.append(f'UUID in {f.relative_to(dst)}: {UUID.search(text).group(0)}')
        for p in PERSONAL:
            m = p.search(text)
            if m:
                problems.append(f'personal path/address in {f.relative_to(dst)}: {m.group(0)}')
    if problems:
        raise SystemExit('RELEASE CHECK FAILED:\n  ' + '\n  '.join(problems))
    files = sorted(str(f.relative_to(dst)) for f in dst.rglob('*') if f.is_file() and f.name != MARKER)
    print(f'release written to {dst} ({len(files)} files), checks passed:')
    print('  ' + '\n  '.join(files))


if __name__ == '__main__':
    main()
