"""The tests make repositories of their own. What a computer tells git to do everywhere, such as to run a hook in every
repository, must not reach them."""
import os

os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
