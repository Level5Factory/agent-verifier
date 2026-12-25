"""Reading: inputs in the forms that agents and their tools write, turned into the one model. No input or output: a
reader takes text and gives records."""
from agent_verifier.read.diff import DiffError, change, parts

__all__ = ['DiffError', 'change', 'parts']
