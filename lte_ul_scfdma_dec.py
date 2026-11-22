"""
LTE uplink window decoder -- Embedded Python Block (GNU Radio 3.10)

Input : complex vectors of 112 = FFT bins 8..119 of each SC-FDMA symbol (stock FFT -> Keep 112 in 128 ->
        Stream to Vector), i.e. sub-carriers -56..+55 around the window centre. Slots marked by the 'slot' tag.
Console: '[why]' once per second = every busy run of one slot with its frequency, strength and the value
        of each test (busy tones per RB, PUCCH test, DMRS match, flatness) -> shows why a burst is (not) decoded.
        '[learn]' every 2 s until the slot structure is learned.
Output message ports:
  'text'      : window lock, DMRS group-hopping / PCI findings          -> Message Debug
  'qpsk', 'qam16', 'qam64', 'qam256' : PUSCH allocations classified as that modulation -> QT Constellation Sink
  'other'     : PUSCH allocations with a matching DMRS but no clean QAM grid (weak phone, UL-MIMO, ...)
  'allocmap'  : PDU f32vector of 180 per decoded radio frame = 20 slots x 9 RBs:
                0 empty, 1 QPSK, 2 16QAM, 3 64QAM, 4 256QAM, 5 unresolved, 6 PUCCH, 7 other energy
                (allocation cut by the window edge, or no DMRS match), 8 narrower than one RB (NB-IoT-like)           -> QT Time Raster (via PDU to Tagged Stream)
  'sync_ctrl' : integer j -> the Sync block's 'ctrl' input (move the slot grid so that the DMRS is symbol 3)

Why an EPB: allocation segmentation, blind DMRS base-sequence search, MMSE equalisation, SC-FDMA
de-spreading (IDFT of a size that changes per phone and per slot), the QAM classifier and the DMRS
group-hopping analysis have no stock blocks. Maths: Python Module `ul`.
"""
import numpy as np
import pmt
from gnuradio import gr


class blk(gr.sync_block):
    def __init__(self, lib=None, decode_every=1, cpu_budget=0.5, f_center=0.0, diag=True, verbose=True):
        gr.sync_block.__init__(self, name='LTE UL Decoder (PUSCH allocations, DMRS, SC-FDMA, QAM)',
                               in_sig=[(np.complex64, 112)], out_sig=None)
        for p in ('text', 'qpsk', 'qam16', 'qam64', 'qam256', 'other', 'allocmap', 'sync_ctrl'):
            self.message_port_register_out(pmt.intern(p))
        self.verbose = verbose
        self.dec = lib.Decoder(log=self._log, msg=self._msg, const=self._const, vec=self._vec,
                               req=lambda j: self.message_port_pub(pmt.intern('sync_ctrl'), pmt.from_long(int(j))),
                               decode_every=decode_every, cpu_budget=cpu_budget, f_center=f_center or None,
                               diag=diag) if lib is not None else None
        self.grid = None
        self.n = 0
        self.info = None

    def _log(self, s):
        if self.verbose:
            print(s, flush=True)

    def _msg(self, s):
        self.message_port_pub(pmt.intern('text'), pmt.intern(s))

    def _const(self, name, z):
        z = np.asarray(z, np.complex64)
        z = z / (np.sqrt(np.mean(np.abs(z) ** 2)) + 1e-12)
        self.message_port_pub(pmt.intern(name), pmt.cons(pmt.PMT_NIL, pmt.init_c32vector(len(z), z)))

    def _vec(self, name, v):
        v = np.asarray(v, np.float32)
        self.message_port_pub(pmt.intern(name), pmt.cons(pmt.PMT_NIL, pmt.init_f32vector(len(v), v)))

    def work(self, input_items, output_items):
        inp = input_items[0]
        if self.dec is None:
            return len(inp)
        base = self.nitems_read(0)
        starts = sorted((t.offset - base, t.value)
                        for t in self.get_tags_in_window(0, 0, len(inp), pmt.intern('slot')))
        bounds = [s for s, _ in starts] + [len(inp)]
        if starts and starts[0][0] > 0:
            self._fill(inp[:starts[0][0]])
        for j, (s, val) in enumerate(starts):
            self.grid = np.zeros((7, 112), np.complex64)
            self.n = 0
            self.info = {'epoch': pmt.to_long(pmt.tuple_ref(val, 0)), 'slot': pmt.to_long(pmt.tuple_ref(val, 1))}
            self._fill(inp[s:bounds[j + 1]])
        if not starts:
            self._fill(inp)
        return len(inp)

    def _fill(self, v):
        if self.grid is None or len(v) == 0:
            return
        k = min(7 - self.n, len(v))
        self.grid[self.n:self.n + k] = v[:k]
        self.n += k
        if self.n == 7:
            try:
                self.dec.feed_slot(self.grid, self.info)
            except Exception as e:                      # never let one bad slot stop the flowgraph
                print('[decoder] slot %d: %s' % (self.info['slot'], e), flush=True)
            self.grid = None
