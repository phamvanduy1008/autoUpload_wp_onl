"""Run the desktop suite in a disposable workspace, including child processes."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0,str(root))
    sys.path.append(str(root/".phase0_lib"))
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(CATALOGUE_WORKSPACE=tmp,QT_QPA_PLATFORM="offscreen",
                          PYTHONPATH=os.pathsep.join([str(root),str(root/".phase0_lib")]))
        shutil.copy("engine.py",tmp)
        suite = unittest.defaultTestLoader.discover("tests",top_level_dir=".")
        if suite.countTestCases() < 180:
            raise RuntimeError("Missing release tests")
        return not unittest.TextTestRunner().run(suite).wasSuccessful()


if __name__ == "__main__":
    sys.exit(main())
