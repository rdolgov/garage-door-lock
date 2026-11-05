"""Bounded HTTP access to one daemon status sampler, without stale caching.

An unavailable collector/model lock must not tie up an unbounded number of
status workers. Timed-out callers leave the sole callback running, and later
callers join it until it finishes. A completed result is never reused by a new
read; every new read after completion starts a fresh sample. An invalidation
race permits one replacement, charged to the original deadline.
"""
import math
import threading
import time


class StatusPending(RuntimeError):
    """No sufficiently fresh, current-generation sample is available in budget."""


class _Sample:
    def __init__(self, generation, started):
        self.generation, self.started = generation, started
        self.done = threading.Event()
        self.value, self.error = None, None


class StatusProbe:
    def __init__(self, callback, *, timeout=1., max_sample_age=1.5, clock=None):
        self._callback = callback
        self.timeout = self._seconds(timeout, 'timeout')
        self.max_sample_age = self._seconds(max_sample_age, 'maximum sample age')
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._sample = None
        self._generation = 0
        self._closed = False

    @staticmethod
    def _seconds(value, name):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('Status '+name+' must be positive and finite.')
        return float(value)

    def invalidate(self):
        # Never replace a running callback with a second worker. Its result is
        # obsolete, but its completion still gates creation of the next worker.
        with self._lock:
            self._generation += 1

    def close(self):
        # A sampler may be stuck inside a storage/driver lock. It is a daemon;
        # shutdown must not wait for it or try to kill a Python thread.
        with self._lock:
            self._closed = True
            self._generation += 1

    def _run(self, sample):
        try:
            sample.value = self._callback()
        except BaseException as exc:
            # Always release waiters, including if a custom embedding callback
            # exits unexpectedly. Do not propagate process-control exceptions
            # into an unrelated HTTP request thread.
            sample.error = exc if isinstance(exc, Exception) else RuntimeError('Status sampler exited unexpectedly.')
        finally:
            sample.done.set()

    def read(self, *, timeout=None, max_sample_age=None):
        budget = self.timeout if timeout is None else self._seconds(timeout, 'timeout')
        maximum_age = self.max_sample_age if max_sample_age is None else self._seconds(max_sample_age, 'maximum sample age')
        deadline = self._clock()+budget
        # A control POST invalidates samples begun before its mutation. Wait for
        # that sole worker to finish before replacing it, and charge a retry to
        # this same deadline. Only one replacement is allowed per read, avoiding
        # worker churn if controls repeatedly invalidate a fast callback.
        for attempt in range(2):
            with self._lock:
                if self._closed:
                    raise StatusPending('Status probe is closed.')
                if self._clock() >= deadline:
                    raise StatusPending('Status sampler is still pending.')
                sample = self._sample
                if sample is None or sample.done.is_set():
                    sample = _Sample(self._generation, self._clock())
                    self._sample = sample
                    threading.Thread(target=self._run, args=(sample,), name='dashboard-status-sample', daemon=True).start()
            if not sample.done.wait(max(0., deadline-self._clock())):
                raise StatusPending('Status sampler is still pending.')
            now = self._clock()
            with self._lock:
                if self._closed:
                    raise StatusPending('Status probe is closed.')
                if sample.generation != self._generation:
                    if attempt == 0 and now < deadline:
                        continue
                    raise StatusPending('Status sample was invalidated.')
                if now > deadline or now-sample.started > maximum_age:
                    raise StatusPending('Status sample is too old.')
            if sample.error is not None:
                raise sample.error
            return sample.value
