#!/bin/sh
# step-to-glb launcher (macOS / Linux): runs step2glb.py with a working Python 3.
# Tries python3 / python on PATH, then the Python that ships inside FreeCAD -
# so FreeCAD is the only real requirement.
here=$(cd "$(dirname "$0")" && pwd)
for name in python3 python; do
  py=$(command -v "$name" 2>/dev/null) || continue
  # macOS: /usr/bin/python3 is only a stub until the Xcode command-line tools are installed,
  # and running it pops up an install dialog - skip it in that case.
  if [ "$py" = /usr/bin/python3 ] && [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then
    continue
  fi
  if "$py" -c 'import sys; sys.exit(sys.version_info[0] != 3)' >/dev/null 2>&1; then
    exec "$py" "$here/step2glb.py" "$@"
  fi
done
for py in /Applications/FreeCAD*.app/Contents/Resources/bin/python3 \
          /Applications/FreeCAD*.app/Contents/Resources/bin/python \
          "$HOME"/Applications/FreeCAD*.app/Contents/Resources/bin/python3 \
          "$HOME"/Applications/FreeCAD*.app/Contents/Resources/bin/python; do
  if [ -x "$py" ]; then
    exec "$py" "$here/step2glb.py" "$@"
  fi
done
echo "step2glb: no Python 3 and no FreeCAD found. FreeCAD brings its own Python - install it with:" >&2
echo "  brew install --cask freecad   (macOS; or the .dmg from freecad.org)" >&2
exit 9
