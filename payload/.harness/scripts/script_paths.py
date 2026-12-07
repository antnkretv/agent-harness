# Импорт ставит папки скриптов и lib в начало sys.path.
from __future__ import annotations

import os
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
FOLDERS = [SCRIPTS, *sorted(entry.path for entry in os.scandir(SCRIPTS) if entry.is_dir() and entry.name[0] not in "._"),
           os.path.normpath(os.path.join(SCRIPTS, "..", "lib"))]
# Не PYTHONPATH: его унаследуют дочерние процессы, и раннер базы в круге ревью взял бы модули ветки PR.
sys.path[:] = [*FOLDERS, *(path for path in sys.path if path not in FOLDERS)]
