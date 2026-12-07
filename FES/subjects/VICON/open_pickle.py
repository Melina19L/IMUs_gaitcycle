import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, "/Users/melinalasfargues/Desktop/GitHub/IMUs_gaitcycle/FES/subjects/VICON")
import pickle

with open(os.path.join(_HERE, "trial1sorosh_plot.pkl"), "rb") as f:
    data = pickle.load(f)
