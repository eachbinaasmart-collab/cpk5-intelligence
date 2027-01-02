"""Immutable-read cache scoped to a trusted authenticated process, never to disk."""
from copy import deepcopy
from app.pmu_archive import PMUArchiveError

class IntegrityScope:
    """Cache successes only; prevent caller mutation and bound background IO.

    A new scope must be created on every runner/restart. This is not a durable
    proof or a way to bypass independent D1 verification on later days.
    """
    def __init__(self,reader,*,max_reads=240,deadline=None,clock=None):
        self.reader=reader;self.max_reads=max_reads;self.deadline=deadline;self.clock=clock
        self.reads=0;self.cache={}
    def _read(self,key,fn):
        if key not in self.cache:
            if self.reads>=self.max_reads or (self.deadline is not None and self.clock()>=self.deadline):
                raise PMUArchiveError('INTEGRITY_BUDGET_DEFERRED')
            self.reads+=1
            self.cache[key]=deepcopy(fn())
        return deepcopy(self.cache[key])
    def read(self,ref):
        return self._read(('snapshot',ref),lambda:self.reader.read(ref))
    def read_forecast_commitment(self,**identity):
        return self._read(('forecast',tuple(sorted(identity.items()))),lambda:self.reader.read_forecast_commitment(**identity))
    def read_settlement_commitment(self,**identity):
        return self._read(('settlement',tuple(sorted(identity.items()))),lambda:self.reader.read_settlement_commitment(**identity))
