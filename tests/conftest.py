"""The tests draw with matplotlib's own defaults, also in the programs they start: the pictures depend on the font, and
a matplotlibrc of the machine may name another one."""
import os

import matplotlib

os.environ["MATPLOTLIBRC"] = os.path.join(matplotlib.get_data_path(), "matplotlibrc")
matplotlib.rcdefaults()
