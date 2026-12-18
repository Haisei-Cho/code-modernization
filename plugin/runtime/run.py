"""Entry point used by the launchers in bin/: runs the ``cm`` package without installing it.

The launchers start Python with ``-I`` (isolated mode), which leaves this script's directory off
``sys.path``, so it is added here explicitly and nothing from the workspace can shadow the runtime.
"""

import os
import sys

if sys.version_info < (3, 14):
    sys.stderr.write("code-modernization: Python 3.14 以上が必要です（現在: %d.%d）。\n" % sys.version_info[:2])
    raise SystemExit(3)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.argv[1:2] == ["hook"] and len(sys.argv) == 3:  # the agent waits for a hook: no command line to load
    from pathlib import Path

    from cm.hooks import main as hook  # noqa: E402

    raise SystemExit(hook(sys.argv[2], Path.cwd()))

from cm.cli import main  # noqa: E402

raise SystemExit(main())
