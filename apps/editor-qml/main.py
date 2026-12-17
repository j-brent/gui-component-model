"""Generated launcher. Run:  python3 main.py   (or --replay SCRIPT --golden TRACE for the conformance test)"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))          # the repository root, for the rcm package

from rcm.hosts.qt_host import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(spec=HERE / '../../specs/editor/editor.yaml', qml=HERE / "Main.qml", clickmap=HERE / "clickmap.json", argv=sys.argv[1:], sim=HERE / '../../specs/editor/sim.yaml', sim_clickmap=HERE / "sim-clickmap.json"))
