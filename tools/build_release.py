"""Build a clean copy of the mod for uploading to the Steam Workshop.

The launcher uploads the whole mod folder, so uploading the repository would
ship .git, tools/, docs/ and so on. This copies only what players need into
the CK3 mod folder (Documents/Paradox Interactive/Crusader Kings III/mod/
feudal_hr) and registers it with the launcher as its own mod, so the same copy
can be tested and uploaded.

  python tools/build_release.py

Then in the launcher: Mods -> Upload mod -> "Feudal HR: Recruit Aptitudes".

After the first upload the launcher adds remote_file_id to the uploaded
descriptor. The next build copies it back into the repository's
descriptor.mod; commit that, or later uploads create a new Workshop item.
"""
import os
import re
import shutil
import sys

MOD_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_MOD_DIR = os.path.join(os.path.expanduser('~'), 'Documents', 'Paradox Interactive',
                            'Crusader Kings III', 'mod')
DIST = os.path.join(USER_MOD_DIR, 'feudal_hr')
LAUNCHER_FILE = os.path.join(USER_MOD_DIR, 'feudal_hr.mod')

SHIP = ['descriptor.mod', 'thumbnail.png', 'common', 'gui', 'localization']
THUMBNAIL_MAX = 1024 * 1024


def read(path):
    with open(path, encoding='utf-8-sig') as f:
        return f.read()


def remote_id(path):
    if os.path.isfile(path):
        m = re.search(r'^remote_file_id\s*=\s*"(\d+)"', read(path), re.M)
        return m.group(1) if m else None
    return None


def main():
    thumb = os.path.join(MOD_ROOT, 'thumbnail.png')
    if not os.path.isfile(thumb):
        sys.exit('thumbnail.png is missing from the mod folder.')
    if os.path.getsize(thumb) > THUMBNAIL_MAX:
        sys.exit('thumbnail.png is over 1 MB; the Workshop will reject it.')

    # Keep the Workshop id the launcher wrote after an earlier upload.
    repo_descriptor = os.path.join(MOD_ROOT, 'descriptor.mod')
    uploaded = remote_id(os.path.join(DIST, 'descriptor.mod')) or remote_id(LAUNCHER_FILE)
    if uploaded and not remote_id(repo_descriptor):
        with open(repo_descriptor, 'a', encoding='utf-8', newline='\n') as f:
            f.write(f'remote_file_id="{uploaded}"\n')
        print(f'Added remote_file_id="{uploaded}" to descriptor.mod - commit it.')

    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)
    for name in SHIP:
        src = os.path.join(MOD_ROOT, name)
        dst = os.path.join(DIST, name)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)

    descriptor = read(repo_descriptor)
    if not descriptor.endswith('\n'):
        descriptor += '\n'
    with open(LAUNCHER_FILE, 'w', encoding='utf-8', newline='\n') as f:
        f.write(descriptor + f'path="{DIST.replace(os.sep, "/")}"\n')

    count = sum(len(files) for _, _, files in os.walk(DIST))
    print(f'Built {DIST} ({count} files)')
    print(f'Registered with the launcher as {LAUNCHER_FILE}')


if __name__ == '__main__':
    main()
