"""The tests make repositories of their own. What a computer tells git to do everywhere, such as to run a hook in every
repository, must not reach them."""
import os

for name in [x for x in os.environ if x.startswith('GIT_CONFIG') or x == 'GIT_TEMPLATE_DIR']:
    del os.environ[name]
os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
