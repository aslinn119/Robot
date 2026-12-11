from distutils.core import setup
from catkin_pkg.python_setup import generate_distutils_setup

setup(**generate_distutils_setup(packages=['robot_strategy', 'robot_strategy.v2_session'], package_dir={'': 'src'}))
