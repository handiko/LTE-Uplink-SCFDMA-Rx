"""
LTE uplink front end -- Embedded Python Block (GNU Radio 3.10)

Input : complex @ 1.92 MS/s, a ~1.7 MHz window somewhere inside an LTE uplink carrier (stock DC Blocker,
        Xlating filter and Rational Resampler in front).
Message input 'ctrl': an integer j from the decoder = "what you call symbol 0 is really symbol j of the slot"
        (the decoder finds the DMRS, which is always symbol 3). The slot grid is moved once.
Output: complex vectors of 128 = one SC-FDMA symbol with its cyclic prefix removed (window 4 samples early)
        and the sub-carrier grid moved onto the FFT bins; 7 vectors per 0.5 ms slot. The first vector of
        every slot carries the tag 'slot' = (epoch, slot counter).

Why an EPB: the uplink has no sync signal. Timing and frequency come from cyclic-prefix correlation folded
over the slot (7 prefixes of 10/9/9/9/9/9/9 samples per 960), tracked against RTL clock drift; stripping the
alternating prefix on that grid has no stock equivalent (Keep M in N needs a constant period, and no stock
block re-times on a correlation peak). The FFT and sub-carrier selection that follow are stock blocks.
All maths lives in the Python Module `ul` (passed in as `lib`).
"""
import numpy as np
import pmt
from gnuradio import gr


class blk(gr.basic_block):
    def __init__(self, lib=None, verbose=True):
        gr.basic_block.__init__(self, name='LTE UL Sync (CP timing, CFO, CP removal)',
                                in_sig=[np.complex64], out_sig=[(np.complex64, 128)])
        self.lib = lib
        self.verbose = verbose
        self.set_tag_propagation_policy(gr.TPP_DONT)
        self.sync = lib.Sync(log=self._log) if lib is not None else None
        self.pending = []          # [(slot (7, 128), info)]
        self.pos = 0               # vectors of pending[0] already written
        self.message_port_register_in(pmt.intern('ctrl'))
        self.set_msg_handler(pmt.intern('ctrl'), self._ctrl)

    def _log(self, s):
        if self.verbose:
            print(s, flush=True)

    def _ctrl(self, msg):
        if self.sync is not None and pmt.is_integer(msg):
            self.sync.shift(pmt.to_long(msg))

    def forecast(self, noutput_items, ninputs):
        return [1] * ninputs

    def general_work(self, input_items, output_items):
        inp = input_items[0]
        out = output_items[0]
        if self.sync is None:
            self.consume(0, len(inp))
            return 0
        backlog = 7 * len(self.pending) - self.pos
        if backlog < 280:                         # take input only while the output backlog is small
            self.pending += self.sync.feed(inp.copy())
            self.consume(0, len(inp))
            lag = len(self.sync.buf) / 1.92e6
            if lag > 1.0 and self.nitems_read(0) > getattr(self, '_warn_at', 0):
                self._warn_at = self.nitems_read(0) + int(10 * 1.92e6)
                self._log('[sync] WARNING: %.1f s of samples queued - CPU is not keeping up '
                          '(raise "Decode 1 frame in N")' % lag)
        n = 0
        while self.pending and n < len(out):
            sl, info = self.pending[0]
            if self.pos == 0:
                self.add_item_tag(0, self.nitems_written(0) + n, pmt.intern('slot'),
                                  pmt.make_tuple(pmt.from_long(int(info['epoch'])), pmt.from_long(int(info['slot']))))
            k = min(7 - self.pos, len(out) - n)
            out[n:n + k] = sl[self.pos:self.pos + k]
            n += k
            self.pos += k
            if self.pos == 7:
                self.pending.pop(0)
                self.pos = 0
        return n
