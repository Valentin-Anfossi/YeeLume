#!/usr/bin/env bash
# Prépare et build le POC Android (Kivy) -> APK, et optionally deploy+run sur tel USB.
# Prérequis (une fois) :
#   pip install --user --break-system-packages kivy buildozer cython
#   SDK Android user-local dans ~/android-sdk (jdk, cmdline-tools, platform-tools,
#   platforms;android-34, build-tools;34.0.0) — voir android_poc/README.md
#   tel en USB avec "Débogage USB" ON, accepter la clé RSA.
set -euo pipefail
cd "$(dirname "$0")"

# le packaging buildozer n'embarque que source.dir : on copie la lib depuis la racine
cp -f ../yeelume.py ../miio.py ../miio_aes.py ../provision.py .
cp -f ../assets/icon.png icon.png

export JAVA_HOME="$HOME/android-sdk/jdk"
export ANDROID_HOME="$HOME/android-sdk"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$HOME/.local/bin:$PATH"
export PIP_BREAK_SYSTEM_PACKAGES=1   # buildozer/p4a relancent pip en interne (PEP 668)

# Patch p4a (buildozer embarque son propre python-for-android dans .buildozer/) :
# le `pip install -r requirements.txt` des requirements ne passait pas les tags
# --platform android -> "wheel not supported on this platform". On ajoute les
# tags PEP 738 par arch. Idempotent.
P4A_BUILD=.buildozer/android/platform/python-for-android/pythonforandroid/build.py
if [ -f "$P4A_BUILD" ] && ! grep -q "get_wheel_platform_tags(arch.arch, ctx)" <(sed -n '/venv\/bin\/pip/,+6p' "$P4A_BUILD" | head -8); then
  python3 - "$P4A_BUILD" <<'PYEOF'
import sys
p = sys.argv[1]
s = open(p).read()
old = '''            shprint(sh.bash, '-c', (
                "venv/bin/pip " +
                "install -v --target '{0}' --no-deps -r requirements.txt"
            ).format(ctx.get_site_packages_dir(arch).replace("'", "'\\"'\\"'")),
                    _env=copy.copy(env))'''
new = '''            _tags = PyProjectRecipe.get_wheel_platform_tags(arch.arch, ctx)
            _plat = " ".join("--platform=" + t for t in _tags)
            _pyver = ctx.python_recipe.major_minor_version_string
            shprint(sh.bash, '-c', (
                "venv/bin/pip " +
                "install -v --target '{0}' --no-deps --only-binary=:all: "
                "--python-version " + _pyver + " --implementation cp " + _plat +
                " -r requirements.txt"
            ).format(ctx.get_site_packages_dir(arch).replace("'", "'\\"'\\"'")),
                    _env=copy.copy(env))'''
assert old in s, "p4a build.py pattern not found (version drift?)"
open(p, "w").write(s.replace(old, new))
print("p4a build.py patched (android wheel platform tags)")
PYEOF
fi
# Patch 2 : le self-upgrade `pip install -U pip` crashe sur python 3.14 (état mixte
# pip 25.3/26.x). On épingle la version seedée + || true. Idempotent.
P4A_BUILD2=.buildozer/android/platform/python-for-android/pythonforandroid/build.py
if [ -f "$P4A_BUILD2" ] && grep -q 'pip install -U pip"' "$P4A_BUILD2"; then
  python3 - "$P4A_BUILD2" <<'PYEOF'
import sys
p = sys.argv[1]
s = open(p).read()
old = '"source venv/bin/activate && pip install -U pip"'
new = '"source venv/bin/activate && pip install -U \'pip==25.3\' || true"'
assert old in s, "pip upgrade pattern not found"
open(p, "w").write(s.replace(old, new))
print("p4a build.py patched (pip self-upgrade pinned)")
PYEOF
fi
# Patch 3 : `zip` binaire absent sur l'hôte -> fallback sur `python -m zipfile`.
# Idempotent.
P4A_PY3=.buildozer/android/platform/python-for-android/pythonforandroid/recipes/python3/__init__.py
if [ -f "$P4A_PY3" ] && grep -q 'shprint(sh.zip' "$P4A_PY3" && ! grep -q 'NOTE(yeelume)' "$P4A_PY3"; then
  python3 - "$P4A_PY3" <<'PYEOF'
import sys
p = sys.argv[1]
s = open(p).read()
if "import sys\n" not in s:
    s = s.replace("import subprocess\n", "import subprocess\nimport sys\n", 1)
old = "shprint(sh.zip, '-X', stdlib_zip, *stdlib_filens)"
new = ("try:\n"
       "                shprint(sh.zip, '-X', stdlib_zip, *stdlib_filens)\n"
       "            except Exception:\n"
       "                import zipfile as _zf\n"
       "                with _zf.ZipFile(stdlib_zip, 'w', _zf.ZIP_DEFLATED) as _z:\n"
       "                    for _f in stdlib_filens:\n"
       "                        _z.write(_f, _f[2:] if _f.startswith('./') else _f)")
assert old in s, "zip pattern not found"
open(p, "w").write(s.replace(old, new))
print("p4a python3 recipe patched (zipfile fallback, arcnames preserved)")
PYEOF
fi

buildozer "$@"   # ex: buildozer android debug deploy run
