"""LTE uplink (SC-FDMA) window receiver library (3GPP TS 36.211 sec. 5), normal cyclic prefix.

Used in GRC as a Python Module block with id `ul`. Pure numpy.
Sees a ~1.7 MHz window (112 sub-carriers, about 9 resource blocks) anywhere inside an LTE uplink carrier
at 1.92 MS/s, with no downlink and no cell knowledge:
  * slot timing and the frequency offset (including the uplink half-sub-carrier shift) from the cyclic prefix,
  * the OFDM symbol order inside the slot from the DMRS (the one constant-envelope symbol, index 3),
  * the resource-block grid from the edges of the phones' allocations,
  * each phone's PUSCH allocation in each slot (power, partial-RB edge test),
  * its DMRS base sequence (blind search over the 30 sequence groups) -> channel estimate,
  * MMSE equalisation + SC-FDMA de-spreading (IDFT of the allocation size) -> the QAM symbols,
  * per-symbol phase (4th power + decision-directed) and a QPSK / 16 / 64 / 256-QAM classifier,
  * PUCCH (edge RBs, all symbols constant-envelope) and SRS (comb in the last symbol) detection,
  * from the DMRS group sequence over 20 slots: group hopping on/off, and if on, the cell's PCI and
    the slot number inside the radio frame (the same pseudo-random pattern the phones use).
Tuning, filtering, resampling, FFT and sub-carrier selection are stock GNU Radio blocks."""
import time
import numpy as np

FS = 1.92e6
NFFT = 128
SLOT = 960
CP = [10, 9, 9, 9, 9, 9, 9]
SYM_START = np.concatenate(([0], np.cumsum([c + NFFT for c in CP])[:-1])).astype(int)   # 0,138,275,...,823
WIN_START = SYM_START + np.array(CP)
BACKOFF = 4                                   # FFT window starts 4 samples inside the CP (phones arrive spread in time)
DMRS_SYM = 3
KEEP_OFFSET = 8                               # stock Keep M in N: bins 8..119 after fftshift
NK = 112                                      # kept bins: sub-carrier offsets -56..+55 (x 15 kHz)

# ----------------------------------------------------------------------------------- 36.211 base sequences
_PHI12 = ('bcdaddccdcad ccdddbcaacad ccaaabaacacb bccccbaacadb bdcbcbabcbcd cadbbccbbdac bdaaadcbddac abbbcadbcadc '
          'cadcbbbccdbc cabddbaccccc bdbccaabaadb dcbbddacdcdd caccacccaaac ddadaccdbadd acbabdcdddbc dbcabbccdcba '
          'cdcbcdddbbdb accdadaadcdb adccacaabbca bdcdcbbdabab baccccdcbcab bdbcaaaaacba ccaaaabdacad ccbabacbcdbc '
          'ccdcddbcbaac caddcddcabbd cdaadacbbdba ababadcbcdaa bdadbddaddbb daabbabdadcb')
_PHI24 = ('bdcadbcdadcdadccbcdadaba adaaacaadbcccdcbdaacdcca dbddccaddddcbdbccbabbcdd baccdaccabbcdcdcbdccabab '
          'bbbaabccddbdbcbacbaacabb accdbcdcacaccbbdbadaaacc ccbbdaadacbbcbccbabcbdba addbbabdcdcdccbdcbcdabbc '
          'acdacbadadbbbbcaaacaaaca ccaddbabdadddbccacbccacc bcaadbdbbaaabaacbcddbcbd cddaacdcbaaaddaddbadbcac '
          'cddcccbbcadbccaddbadabab dbbbbabddcbcdddbccacdbad aadcdcadcdccddbbacabdccd bbcacdacbabdcdcbaabbaaab '
          'badbbbbccadcddcbcacaccab cdbddbacbadddbccdbabdbbb cccccbdbaccdacabccaadcca cddcbadbdddacbcbabcdbdaa '
          'badaaabbabadcdabdbcbdacb aaccbcbcbdcabcbcbbddabca abadcbabaadadabcdcacddba bbbbdddcddacdbdbddadcbdd '
          'cbddbadabbdbdbbccccbbabd cbcbdbdccbbaccacdaccaabb abcdccabbadadcadacbcaccc baddccdbabbbdcaabdababab '
          'babbcabbcbaccacaadccbdbb ccbbabdbdbcdcbdcdaacbbcd')
_PV = {'a': -3, 'b': -1, 'c': 1, 'd': 3}
PHI12 = np.array([[_PV[c] for c in w] for w in _PHI12.split()])
PHI24 = np.array([[_PV[c] for c in w] for w in _PHI24.split()])


def _prime_below(n):
    for p in range(n - 1, 1, -1):
        if all(p % d for d in range(2, int(p ** 0.5) + 1)):
            return p
    return 2


_bank = {}


def base_bank(M):
    """All base sequences r_uv(n) of length M (36.211 5.5.1): array (n_seq, M) and the list of (u, v)."""
    if M in _bank:
        return _bank[M]
    seqs, uv = [], []
    if M == 12 or M == 24:
        T = PHI12 if M == 12 else PHI24
        for u in range(30):
            seqs.append(np.exp(1j * np.pi * T[u] / 4))
            uv.append((u, 0))
    else:
        N = _prime_below(M)
        m = np.arange(M) % N
        for v in ((0, 1) if M >= 72 else (0,)):
            for u in range(30):
                qb = N * (u + 1) / 31.0
                q = int(np.floor(qb + 0.5)) + v * (-1) ** int(np.floor(2 * qb))
                seqs.append(np.exp(-1j * np.pi * q * m * (m + 1) / N))
                uv.append((u, v))
    b = np.array(seqs)
    _bank[M] = (b, uv)
    _bankc[M] = (np.conj(b), (np.arange(M) - 1) % M, (np.arange(M) + 1) % M)
    return _bank[M]


_bankc = {}


VALID_L = sorted({2 ** a * 3 ** b * 5 ** c for a in range(7) for b in range(5) for c in range(4)
                  if 2 ** a * 3 ** b * 5 ** c <= 110})


# ----------------------------------------------------------------------------------- Gold sequence (group hopping)
def gold(c_init, n):
    nc, tot = 1600, n + 1600
    x1 = np.zeros(tot + 31, np.uint8)
    x2 = np.zeros(tot + 31, np.uint8)
    x1[0] = 1
    x2[:31] = [(int(c_init) >> i) & 1 for i in range(31)]
    for i in range(tot):
        x1[i + 31] = x1[i + 3] ^ x1[i]
        x2[i + 31] = x2[i + 3] ^ x2[i + 2] ^ x2[i + 1] ^ x2[i]
    return (x1[nc:nc + n] ^ x2[nc:nc + n]).astype(np.uint8)


def f_gh_table():
    """f_gh(ns) for every c_init = floor(PCI/30) (0..16) and slot ns (0..19), 36.211 5.5.1.3."""
    t = np.zeros((17, 20), int)
    w = 2 ** np.arange(8)
    for ci in range(17):
        c = gold(ci, 160)
        for ns in range(20):
            t[ci, ns] = int(np.sum(c[8 * ns:8 * ns + 8] * w)) % 30
    return t


_FGH = None


def infer_pci(u_obs):
    """u_obs: dict {relative slot index: sequence group u} from consecutive slots.
    Group hopping on: u(ns) = (f_gh(ns) + PCI mod 30 + delta_ss) mod 30, f_gh from c_init = floor(PCI/30).
    Returns a list of (matches, PCI (assuming delta_ss = 0), slot-number offset)."""
    global _FGH
    if _FGH is None:
        _FGH = f_gh_table()
    ks = np.array(sorted(u_obs))
    us = np.array([u_obs[k] for k in ks])
    out = []
    for ci in range(17):
        for off in range(20):
            pred = _FGH[ci, (ks + off) % 20]
            fss = (us - pred) % 30
            vals, cnt = np.unique(fss, return_counts=True)
            j = int(np.argmax(cnt))
            pci = 30 * ci + int(vals[j])
            if pci < 504:
                out.append((int(cnt[j]), pci, off))
    out.sort(reverse=True)
    return out


# ----------------------------------------------------------------------------------- QAM (same classifier as lte_mib_qam)
QAM_M = [4, 16, 64, 256]


def qam_levels(M):
    m = int(np.sqrt(M))
    lv = np.arange(-(m - 1), m, 2, dtype=float)
    return lv / np.sqrt(2 * (M - 1) / 3)


QAM_LV = {M: qam_levels(M) for M in QAM_M}
QAM_FLOOR = {M: 2 * (QAM_LV[M][1] - QAM_LV[M][0]) ** 2 / 12 for M in QAM_M}
QAM_NAME = {4: 'QPSK', 16: '16QAM', 64: '64QAM', 256: '256QAM', None: 'unresolved'}
ACCEPT = {4: 0.35, 16: 0.4, 64: 0.65, 256: 0.4}


def qam_slice(z, M):
    lv = QAM_LV[M]
    d = lv[1] - lv[0]
    hi = len(lv) - 1
    re = np.minimum(np.maximum(np.rint((z.real - lv[0]) * (1.0 / d)), 0), hi)
    im = np.minimum(np.maximum(np.rint((z.imag - lv[0]) * (1.0 / d)), 0), hi)
    return (re * d + lv[0]) + 1j * (im * d + lv[0])


def qam_fit(z, M, it=2):
    """Decision-directed complex gain fit to M-QAM. Returns (normalised symbols, EVM (linear))."""
    z = z * (1.0 / (np.sqrt(np.mean(z.real ** 2 + z.imag ** 2)) + 1e-12))
    for _ in range(it):
        q = qam_slice(z, M)
        g = np.vdot(q, z) / (np.vdot(q, q).real + 1e-12)
        z = z * (1.0 / (g + 1e-12))
    e = z - qam_slice(z, M)
    return z, float(np.mean(e.real ** 2 + e.imag ** 2))


def classify(z):
    best = None
    for M in QAM_M:
        zz, evm = qam_fit(z, M)
        r = evm / QAM_FLOOR[M]
        if r < ACCEPT[M]:
            return M, zz, evm, r
        if best is None or r < best[3]:
            best = (None, zz, evm, r)
    return best


# ----------------------------------------------------------------------------------- front end
_TRK_IDX = np.array([[SYM_START[l] + d + (1 if l == 0 else 0) + np.arange(9) for l in range(7)]
                     for d in range(-3, 4)])                       # (7 offsets, 7 symbols, 9 samples)


class Sync(object):
    """Slot timing + frequency offset from cyclic-prefix correlation, folded over the 0.5 ms slot.

    The uplink has no sync signal, but every SC-FDMA symbol carries a cyclic prefix: correlating the signal with
    itself 128 samples later peaks 7 times per 960-sample slot. The phase of that correlation measures the
    offset of the sub-carrier grid from the FFT bins modulo 15 kHz; for the uplink it includes the 7.5 kHz half-
    sub-carrier shift (the prefix is the negated end of the symbol), so removing it puts the sub-carriers on bins.
    Output: one slot = 7 x 128 samples (CP removed, window 4 samples early), with info dict."""

    ACQ_SLOTS = 60
    TRACK_SLOTS = 20

    def __init__(self, log=print):
        self.log = log
        self.epoch = 0
        self.reset()

    def reset(self):
        self.buf = np.zeros(0, np.complex64)
        self.buf0 = 0
        self.locked = False
        self.cfo = 0.0
        self.phase = 0.0
        self.next_start = 0
        self.slot = 0
        self.acc = None
        self.nacc = 0
        self.tacc = 0.0
        self.want_shift = None
        self.qual = []

    def _gamma(self, x):
        """Sliding 9-sample CP correlation and energy."""
        c = x[:-NFFT] * np.conj(x[NFFT:])
        e = 0.5 * (np.abs(x[:-NFFT]) ** 2 + np.abs(x[NFFT:]) ** 2)
        k = np.ones(9)
        g = np.convolve(c, k, 'valid')
        en = np.convolve(e, k, 'valid')
        return g, en

    def _acquire(self):
        need = self.ACQ_SLOTS * SLOT + NFFT + 16
        if len(self.buf) < need:
            return False
        x = self.buf[:need].astype(complex)
        g, en = self._gamma(x)
        n = self.ACQ_SLOTS * SLOT
        G = g[:n].reshape(self.ACQ_SLOTS, SLOT).sum(0)
        E = en[:n].reshape(self.ACQ_SLOTS, SLOT).sum(0)
        o = np.arange(SLOT)
        idx = (o[:, None] + SYM_START[None, :]) % SLOT
        score = np.abs(G[idx]).sum(1)
        best = int(np.argmax(score))
        rho = score[best] / (E[idx[best]].sum() + 1e-20)
        # contrast against positions between the prefixes
        mid = (idx[best] + 68) % SLOT
        contrast = score[best] / (np.abs(G[mid]).sum() + 1e-20)
        if rho < 0.15 or contrast < 3:
            self.log('[sync] searching... CP correlation %.2f, contrast %.1f (no uplink activity strong enough yet)'
                     % (rho, contrast))
            self.buf = self.buf[n // 2:]
            self.buf0 += n // 2
            return False
        acc = np.sum(G[idx[best]])
        self.cfo = -np.angle(acc) * FS / (2 * np.pi * NFFT)
        self.next_start = self.buf0 + best
        while self.next_start - self.buf0 < BACKOFF + 4:
            self.next_start += SLOT
        self.phase = 0.0
        self.locked = True
        self.epoch += 1
        self.slot = 0
        self.acc = None
        self.nacc = 0
        self.log('[sync] locked: CP correlation %.2f (contrast %.1f), grid offset %+.1f Hz from the FFT bins '
                 '(includes the 7.5 kHz uplink half-sub-carrier shift)' % (rho, contrast, self.cfo))
        return True

    def shift(self, j):
        """From the decoder: what this block calls symbol 0 is really symbol j of the slot."""
        self.want_shift = int(j) % 7

    def feed(self, samples):
        self.buf = np.concatenate((self.buf, np.asarray(samples, np.complex64)))
        out = []
        while True:
            if not self.locked:
                if not self._acquire():
                    break
                continue
            if self.want_shift is not None:
                j, self.want_shift = self.want_shift, None
                adv = SLOT - SYM_START[j] if j else 0
                self.next_start += adv
                self.phase = (self.phase - 2 * np.pi * self.cfo * adv / FS) % (2 * np.pi)
                self.epoch += 1
                self.log('[sync] slot grid moved by %d samples (symbol %d was the slot start)' % (adv, j))
            rel = self.next_start - self.buf0
            if len(self.buf) < rel + SLOT + NFFT + 8:
                break
            seg = self.buf[rel - BACKOFF - 4: rel + SLOT + NFFT + 4].astype(complex)
            ph = self.phase - 2 * np.pi * self.cfo * (np.arange(len(seg)) - BACKOFF - 4) / FS
            x = seg * np.exp(1j * ph)
            o = BACKOFF + 4                                   # index of the slot start in x
            sl = np.stack([x[o + WIN_START[l] - BACKOFF: o + WIN_START[l] - BACKOFF + NFFT] for l in range(7)])
            out.append((sl.astype(np.complex64), {'slot': self.slot, 'epoch': self.epoch, 'cfo': self.cfo}))
            # tracking: CP correlation at -3..+3 samples around each of the 7 prefixes (one fancy-index gather)
            a = x[o + _TRK_IDX]
            b = x[o + _TRK_IDX + NFFT]
            A = np.sum(a * np.conj(b), axis=(1, 2))
            a0, b0 = a[3], b[3]
            Ee = 0.5 * float(np.sum(a0.real ** 2 + a0.imag ** 2 + b0.real ** 2 + b0.imag ** 2))
            self.acc = A if self.acc is None else self.acc + A
            self.eacc = Ee if self.nacc == 0 else self.eacc + Ee
            self.nacc += 1
            step = 0
            if self.nacc >= self.TRACK_SLOTS:
                m = np.abs(self.acc)
                q = m[3] / (self.eacc + 1e-20)
                self.qual = (self.qual + [q])[-100:]
                if q > 0.1:
                    k = int(np.argmax(m))
                    frac = 0.0
                    if 0 < k < 6:
                        a, b0, c = m[k - 1], m[k], m[k + 1]
                        den = a - 2 * b0 + c
                        if den < 0:
                            frac = 0.5 * (a - c) / den
                    self.tacc += 0.5 * (k - 3 + frac)
                    step = int(np.round(self.tacc))
                    self.tacc -= step
                    res = -np.angle(self.acc[k]) * FS / (2 * np.pi * NFFT)
                    self.cfo += 0.3 * float(np.clip(res, -500.0, 500.0))
                self.acc = None
                self.nacc = 0
            adv = SLOT + step
            self.phase = (self.phase - 2 * np.pi * self.cfo * adv / FS) % (2 * np.pi)
            self.next_start += adv
            self.slot += 1
            if self.slot % 4000 == 0:
                self.log('[sync] tracking: CFO %+.1f Hz, CP correlation quality %.2f' % (
                    self.cfo, float(np.mean(self.qual)) if self.qual else 0.0))
            drop = self.next_start - self.buf0 - 2 * NFFT
            if drop > 0:
                self.buf = self.buf[drop:]
                self.buf0 += drop
        return out


# ----------------------------------------------------------------------------------- decoder
MAP = {'empty': 0, 4: 1, 16: 2, 64: 3, 256: 4, None: 5, 'pucch': 6, 'other': 7, 'subrb': 8}


class Decoder(object):
    """Input: one slot of 7 x 112 FFT bins (stock FFT + Keep 112 in 128) per call.
    Callbacks: log(str), msg(str), const(name, z), vec(name, v), req(j) -> Sync.shift(j)."""

    REPORT_SLOTS = 10000          # ~5 s
    PUCCH_THR = 0.72
    STEP_DB = 1.0                 # power step that marks a possible boundary between two phones

    def __init__(self, log=print, msg=None, const=None, vec=None, req=None, decode_every=1, f_center=None,
                 cpu_budget=0.5,
                 diag=True):
        self.f_center = f_center         # window centre [Hz], only for printing frequencies
        self.diag_on = diag
        self.diag_next = 0
        self.decode_every = max(1, int(decode_every))   # optional fixed thinning: 1 radio frame in every N
        self.cpu_budget = cpu_budget                     # decode busy slots while decode time < budget x real time
        self.credit = 0.0                                # seconds of decode time available
        self.skipped = 0
        self.log = log
        self.msg = msg or (lambda s: None)
        self.const = const or (lambda name, z: None)
        self.vec = vec or (lambda name, v: None)
        self.req = req
        self.hist = np.zeros((400, NK))
        self.nh = 0
        self.N0 = None
        self.zbuf = {k: [] for k in (4, 16, 64, 256, None)}
        self.zhist = {k: np.zeros(0, complex) for k in (4, 16, 64, 256, None)}
        self.zdirty = set()
        self.const_next = 0
        self.debug = None
        self.reset()
        self.st_reset()

    def reset(self):
        self.epoch = None
        self.align = None                 # True once symbol 3 is the DMRS
        self.asked = False
        self.phi = None
        self.lbuf = []
        self.edges = np.zeros(12)
        self.phi_e = None                 # RB grid phase from the edge histogram
        self.health = [0, 0]              # [busy runs tested, runs with a DMRS match] since lock
        self.mapbuf = []
        self.u_obs = {}
        self.uslot0 = None
        self.pci_said = None
        self.ugh = []

    def st_reset(self):
        self.st = {'slots': 0, 'busy': 0, 'regions': 0, 'cls': {k: 0 for k in (4, 16, 64, 256, None)},
                   'evm': {k: [] for k in (4, 16, 64, 256)}, 'trunc': 0, 'nodmrs': 0, 'pucch': 0,
                   'srs': 0, 'sizes': {}, 'snr': [], 'subrb': 0}

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _flat(p):
        m = np.mean(p)
        return np.var(p) / (m * m + 1e-30)

    def _noise(self, P):
        self.hist[self.nh % 400] = P.mean(0)
        self.nh += 1
        if self.nh in (50, 100, 200) or self.nh % 200 == 0:
            n = min(self.nh, 400)
            pct = np.percentile(self.hist[:n], 10, axis=0)
            self.N0 = float(np.median(pct)) / 0.55       # 10th pct of a 7-symbol mean of exponential noise ~ 0.55x

    def _runs(self, mask):
        out = []
        i = 0
        n = len(mask)
        while i < n:
            if mask[i]:
                j = i
                while j < n and mask[j]:
                    j += 1
                out.append((i, j))
                i = j
            else:
                i += 1
        return out

    # ------------------------------------------------------------ learning by DMRS search
    LEARN_SLOTS = 60

    def _dmrs_hit(self, y, M):
        """Cheap DMRS test on one symbol (no channel estimate)."""
        cb, im1, ip1 = _bankc[M]
        Z = np.fft.ifft(y * cb, axis=-1)
        E = Z.real ** 2 + Z.imag ** 2
        pk = (E + E[..., im1] + E[..., ip1]).max(-1) / (E.sum(-1) + 1e-30)     # (..., n_seq)
        s = np.sort(pk, axis=-1)
        thr = {12: 0.8, 24: 0.65}.get(M, 0.45)
        return (s[..., -1] >= thr) & (s[..., -1] >= s[..., -2] + (0.25 if M > 24 else 0.05))

    def _search(self):
        """Try every RB-grid phase (12) x DMRS symbol position (7) on the stored slots; count runs of busy RBs
        in which exactly one symbol matches an LTE DMRS base sequence (PUSCH: only its DMRS does; PUCCH: most
        symbols do, so it is left out). Returns (phi, sym, score, runner-up)."""
        S = np.zeros((12, 7))
        N0 = self.N0
        phis = [self.phi_e] if self.phi_e is not None else range(12)
        for Y, P in self.lbuf:
            binp = P.mean(0) / N0
            for phi in phis:
                nrb = (NK - phi) // 12
                rbp = binp[phi:phi + 12 * nrb].reshape(nrb, 12).mean(1)
                for s, e in self._runs(rbp > 4):
                    L = e - s
                    if L not in VALID_L or L > 9:
                        continue
                    M = 12 * L
                    base_bank(M)
                    hit = self._dmrs_hit(Y[:, phi + 12 * s: phi + 12 * e][:, None, :], M)
                    if hit.sum() == 1:
                        S[phi, int(np.argmax(hit))] += 1
        # symbol: best column vs the best of the other columns (must be clear: 2x);
        # grid phase: best row inside that column (neighbouring phases also match wide chirps, so 1.3x)
        col = S.max(0)
        sym = int(np.argmax(col))
        other_sym = np.max(np.delete(col, sym)) if col.max() > 0 else 0
        phi = self.phi_e if self.phi_e is not None else int(np.argmax(S[:, sym]))
        self._phi_ok = self.phi_e is not None
        return phi, sym, col[sym], other_sym, S

    def _learn(self, Y, P, busy, info):
        if not busy.any() or self.asked:      # shift requested: wait for the re-timed slots (new epoch)
            return
        # RB grid phase: allocation edges fall on multiples of 12 sub-carriers (independent of symbol order)
        if self.phi_e is None:
            for a, b in self._runs(busy):
                if b - a >= 12:
                    if a > 0:
                        self.edges[a % 12] += 1
                    if b < NK:
                        self.edges[b % 12] += 1
            if self.edges.sum() >= 40:
                k = int(np.argmax(self.edges))
                if self.edges[k] >= 0.5 * self.edges.sum():
                    self.phi_e = k
                    self.log('[learn] RB grid from allocation edges: phase %d (%d of %d edges)'
                             % (k, self.edges[k], self.edges.sum()))
                else:
                    self.edges *= 0.5
        self.lbuf.append((Y, P))
        if len(self.lbuf) < self.LEARN_SLOTS:
            return
        phi, sym, best, second, S = self._search()
        self.lbuf = []
        if best >= 8 and best >= 2 * second and self._phi_ok:
            self.phi = phi
            self.nrb = (NK - phi) // 12
            j = (DMRS_SYM - sym) % 7
            if j == 0:
                self.align = True
                self.log('[learn] locked by DMRS search: RB grid phase %d (%d complete RBs), DMRS in symbol 3 '
                         '(%d matching bursts, next best %d)' % (phi, self.nrb, best, second))
                self.msg('Uplink window locked: %d complete resource blocks (%.0f kHz), RB grid phase %d'
                         % (self.nrb, self.nrb * 180, phi))
            elif self.req is not None:
                self.log('[learn] DMRS search: RB grid phase %d, DMRS in symbol %d of the sync block\'s slot '
                         '(%d matching bursts, next best %d) -> moving the slot grid by %d symbols'
                         % (phi, sym, best, second, j))
                self.req(j)
                self.asked = True
        else:
            self.fails = getattr(self, 'fails', 0) + 1
            self.log('[learn] DMRS search not conclusive yet: best %d matching bursts (phase %d, symbol %d), next '
                     'best %d (need >= 8 and 2x) | RB grid %s. Needs in-window LTE PUSCH bursts of 1..9 RBs.'
                     % (best, phi, sym, second, 'phase %d' % self.phi_e if self.phi_e is not None else
                        'not found yet (%d edge votes)' % self.edges.sum()))

    # ------------------------------------------------------------ per-region processing
    def _dmrs(self, y, thr):
        """Blind base-sequence search on the DMRS symbol: the right sequence group turns the symbol into a
        compact channel impulse response (energy in 1-3 taps); a wrong one spreads it out.
        Returns None if no sequence fits, else (metric, u, v, H, nvar)."""
        M = len(y)
        base_bank(M)
        cb, im1, ip1 = _bankc[M]
        Z = np.fft.ifft(y * cb, axis=1)
        E = Z.real ** 2 + Z.imag ** 2
        E3 = E + E[:, im1] + E[:, ip1]
        pk = E3.max(1) / (E.sum(1) + 1e-30)
        i = int(np.argmax(pk))
        p1 = pk[i]
        pk[i] = 0
        if p1 < thr or p1 < pk.max() + (0.25 if M > 24 else 0.05):
            return None
        # channel: remove the linear phase (cyclic shift + delay), smooth across sub-carriers, put it back
        h = y * cb[i]
        slope = np.angle(np.sum(h[1:] * np.conj(h[:-1])))
        k = np.arange(M)
        hr = h * np.exp(-1j * slope * k)
        W = 3 if M <= 12 else (5 if M <= 48 else 7)
        ker = np.ones(W)
        hs = np.convolve(hr, ker, 'same') / np.convolve(np.ones(M), ker, 'same')
        nvar = float(np.mean(np.abs(hr - hs) ** 2)) * W / (W - 1)
        H = hs * np.exp(1j * slope * k)
        uv = _bank[M][1][i]
        return float(p1), uv[0], uv[1], H, max(nvar, 1e-12)

    @staticmethod
    def _phase_fix(X):
        """Per-symbol common phase (residual CFO of this phone, and the phase step between symbols left by an
        unknown whole-sub-carrier tuning offset): 4th power first, then decision-directed. The grid for the
        decisions is guessed from the normalised 4th moment (QPSK 1.0, square 16..256QAM 1.32..1.40); square
        QAM grids look the same after a 90 degree turn, so the 4-fold ambiguity is harmless here."""
        p = X.real ** 2 + X.imag ** 2
        X = X * (1.0 / (np.sqrt(np.mean(p)) + 1e-12))
        th = np.angle(-np.sum(X ** 4, axis=1)) * 0.25
        X = X * np.exp(-1j * th)[:, None]
        m4 = np.mean(p ** 2) / (np.mean(p) ** 2 + 1e-30)
        M = 4 if m4 < 1.16 else 16
        for _ in range(2):
            Xs, _ = qam_fit(X.ravel(), M, 1)
            Xs = Xs.reshape(X.shape)
            Q = qam_slice(Xs, M)
            th = np.angle(np.sum(np.conj(Q) * Xs, axis=1))
            X = Xs * np.exp(-1j * th)[:, None]
        return X

    def _region(self, Y, l_data, b0, L, need_class=False):
        """DMRS check, then (only if it passes) MMSE equalisation, SC-FDMA de-spreading and phase fix.
        Returns ((X, snr, u, v, M, zz, evm) or None, DMRS metric, u)."""
        M = 12 * L
        y = Y[:, b0:b0 + M]
        if 6 in l_data:
            # last symbol of an SRS subframe: either the SRS comb (any phone) or nothing (PUSCH is shortened)
            p = (y.real ** 2 + y.imag ** 2)
            p6, pref = p[6].mean(), np.median(p[[0, 1, 2, 4, 5]].mean(1))
            ev, od = p[6, 0::2].mean(), p[6, 1::2].mean()
            if p6 < 0.3 * pref or max(ev, od) > 3 * min(ev, od) or p6 > 3 * pref:
                l_data = [0, 1, 2, 4, 5]
        d = self._dmrs(y[DMRS_SYM], {12: 0.8, 24: 0.65}.get(M, 0.45))
        if d is None:
            return None, 0.0, None
        metric, u, v, H, nvar = d
        g2 = np.abs(H) ** 2
        w = np.conj(H) / (g2 + nvar)
        bias = np.mean(g2 / (g2 + nvar))
        Xf = y[l_data] * (w / (bias + 1e-12))[None, :]
        X = np.fft.ifft(Xf, axis=1) * np.sqrt(M)                      # SC-FDMA de-spreading (IDFT of size M)
        p = X.real ** 2 + X.imag ** 2
        m4 = np.mean(p ** 2) / (np.mean(p) ** 2 + 1e-30)
        if m4 > (1.7 if need_class else 1.85):   # Gaussian-like (2.0): not one phone's QAM (slice of a wider allocation)
            if need_class:
                return None, metric, u
            return (X, float(np.mean(g2) / nvar), u, v, None, X.ravel() / np.sqrt(np.mean(p)), 1.0), metric, u
        X = self._phase_fix(X)
        Mq, zz, evm, ratio = classify(X.ravel())
        if need_class and Mq is None and (metric < 0.8 or M < 36 or m4 > 1.55):
            return None, metric, u          # a strong DMRS match (>= 3 RB) may stay as 'unresolved' (weak phone)
        return (X, float(np.mean(g2) / nvar), u, v, Mq, zz, evm), metric, u

    # ------------------------------------------------------------ main entry
    def feed_slot(self, Y, info):
        ep = info.get('epoch', 0)
        if self.epoch is not None and ep != self.epoch:
            if self.asked and self.align is not True:
                self.asked = False            # the sync block applied our shift: search again to verify
                self.lbuf = []
                self.log('[learn] slot grid moved; verifying with a new DMRS search')
            else:
                self.log('[decoder] sync re-acquired: learning the slot structure again')
                self.reset()
        self.epoch = ep
        Y = np.asarray(Y, complex)
        P = np.abs(Y) ** 2
        self._noise(P)
        if self.N0 is None:
            return
        busy = P.mean(0) > 4 * self.N0
        self.st['slots'] += 1
        if busy.any():
            self.st['busy'] += 1
        if self.align is not True:
            self._learn(Y, P, busy, info)
            if self.align is not True:
                return
        if (info['slot'] // 20) % self.decode_every:
            return
        # CPU budget: every slot earns budget x 0.5 ms of decode time (capped at 0.3 s, so a burst after a quiet
        # spell is decoded completely); a busy slot is decoded only while there is credit left
        self.credit = min(self.credit + self.cpu_budget * 0.5e-3, 0.3)
        if not busy.any():
            return
        if self.credit <= 0:
            self.skipped += 1
            self.st['skip'] = self.st.get('skip', 0) + 1
            return
        t0 = time.perf_counter()
        self._slot(Y, P, info)
        self.credit -= time.perf_counter() - t0

    def _slot(self, Y, P, info):
        self._cur_slot = info['slot']
        phi, nrb = self.phi, self.nrb
        N0 = self.N0
        # SRS: comb (every other sub-carrier) in the last symbol of the subframe
        p6 = P[6]
        ev, od = p6[0::2].mean(), p6[1::2].mean()
        srs = max(ev, od) > 4 * N0 and max(ev, od) > 5 * min(ev, od)
        if srs:
            self.st['srs'] += 1
        l_data = [0, 1, 2, 4, 5] + ([] if srs else [6])
        rbp = np.array([P[:, phi + 12 * r: phi + 12 * r + 12].mean() for r in range(nrb)]) / N0
        occ = rbp > 4
        lowp = P[:, :phi].mean() / N0 if phi > 0 else 0.0
        hip = P[:, phi + 12 * nrb:].mean() / N0 if phi + 12 * nrb < NK else 0.0
        row = np.zeros(9)
        # PUCCH: single edge-type RBs where EVERY symbol is a cyclic shift of one base sequence
        # narrower than one RB (a few sub-carriers busy): not LTE PUSCH/PUCCH (NB-IoT NPUSCH single/3/6-tone ...)
        binp = P.mean(0) / N0
        tones = np.array([int(np.sum(binp[phi + 12 * r: phi + 12 * r + 12] > 4)) for r in range(nrb)])
        subrb = occ & (tones <= 6)
        self.st['subrb'] += int(subrb.sum())
        row[:nrb][subrb] = MAP['subrb']
        occ = occ & ~subrb
        pucch = np.zeros(nrb, bool)
        rbs = np.where(occ)[0]
        pucch[rbs] = self._pucch_rbs(Y, rbs)
        self.st['pucch'] += int(pucch.sum())
        row[:nrb][pucch] = MAP['pucch']
        for s, e in self._runs(occ & ~pucch):
            trunc_lo = (s == 0 and lowp > 4)
            trunc_hi = (e == nrb and hip > 4)
            segs = self._partition(Y, s, e, l_data, phi, trunc_lo, trunc_hi)
            if not (trunc_lo or trunc_hi):
                self.health[0] += 1
                self.health[1] += any(r is not None for _, _, r in segs)
            for (a0, a1, r) in segs:
                if r is None:
                    row[a0:a1] = MAP['other']
                    continue
                X, snr, u, v, Mq, zz, evm = r
                L = a1 - a0
                self.st['regions'] += 1
                self.st['cls'][Mq] += 1
                self.st['sizes'][L] = self.st['sizes'].get(L, 0) + 1
                self.st['snr'].append(snr)
                if Mq is not None:
                    self.st['evm'][Mq].append(evm)
                row[a0:a1] = MAP[Mq]
                self.zhist[Mq] = np.concatenate((self.zhist[Mq], zz))[-2000:]
                self.zdirty.add(Mq)
                self._u(info['slot'], u)
                if self.debug is not None:
                    self.debug.append((info['slot'], a0, L, Mq, evm, u, snr))
        if self.health[0] >= 400:
            rate = self.health[1] / self.health[0]
            if rate < 0.05:
                self.log('[health] only %d of %d in-window bursts matched a DMRS since lock: the lock is wrong or '
                         'the bursts are not decodable here -> learning again' % (self.health[1], self.health[0]))
                self.align, self.phi, self.lbuf, self.asked = None, None, [], False
                self.edges[:] = 0
                self.phi_e = None
            self.health = [0, 0]
        if self.diag_on and info['slot'] >= self.diag_next:
            self._diag(Y, P, row, binp, tones, rbp, lowp, hip, l_data)
            self.diag_next = info['slot'] + 2000          # at most one report per second
        self.mapbuf.append(row)
        if len(self.mapbuf) == 20:
            self.vec('allocmap', np.concatenate(self.mapbuf))
            self.mapbuf = []
        if self.zdirty and info['slot'] >= self.const_next:         # refresh plots on new symbols, <= 20 per s
            for M in self.zdirty:
                self.const({4: 'qpsk', 16: 'qam16', 64: 'qam64', 256: 'qam256', None: 'other'}[M], self.zhist[M])
            self.zdirty = set()
            self.const_next = info['slot'] + 100
        if self.st['slots'] >= self.REPORT_SLOTS:
            self._report()
            self.st_reset()

    def _pucch_rbs(self, Y, rbs):
        """PUCCH formats 1/2: every symbol of the RB is (a sum of) cyclic shifts of the same 12-long base sequence,
        so with the right group u every symbol collapses to a few taps. A 1-RB PUSCH does that only in symbol 3
        (its DMRS), which is left out of the test. Returns a bool per RB in `rbs`."""
        if len(rbs) == 0:
            return np.zeros(0, bool)
        base_bank(12)
        cb = _bankc[12][0]
        phi = self.phi
        y = np.stack([Y[[0, 1, 2, 4, 5, 6], phi + 12 * r: phi + 12 * r + 12] for r in rbs])     # (n, 6, 12)
        Z = np.fft.ifft(y[:, :, None, :] * cb[None, None, :, :], axis=3)                       # (n, 6, 30, 12)
        E = Z.real ** 2 + Z.imag ** 2
        top = np.sort(E, axis=3)[..., -3:].sum(3) / (E.sum(3) + 1e-30)
        self._pq = top.mean(1).max(1)
        return self._pq > self.PUCCH_THR

    def _partition(self, Y, s, e, l_data, phi, trunc_lo, trunc_hi):
        nrb_ = self.nrb
        """Split an occupied run of RBs into phones: the whole run first; if its DMRS does not match one base
        sequence, the split (into valid allocation sizes) that explains the most RBs with matching DMRS.
        A segment touching a window edge whose partial RB is also busy is cut off (cannot be de-spread)."""
        cache = {}

        # batched DMRS pre-screen: for every allocation size, all start positions in one FFT
        hits = set()
        y3 = Y[DMRS_SYM]
        for L in VALID_L:
            if L > e - s:
                break
            M = 12 * L
            base_bank(M)
            starts = np.arange(s, e - L + 1)
            idx = phi + 12 * starts[:, None] + np.arange(M)[None, :]
            ok = self._dmrs_hit(y3[idx][:, None, :], M)
            hits.update((int(j), int(j) + L) for j in starts[ok])

        def test(a0, a1):
            if (a0, a1) not in cache:
                L = a1 - a0
                if L not in VALID_L or (a0 == s and trunc_lo) or (a1 == e and trunc_hi) or (a0, a1) not in hits:
                    cache[(a0, a1)] = None
                else:
                    # pieces of a run must also give a clean QAM grid: a slice of a wider phone's DMRS
                    # (a chirp) can match a shorter base sequence, its data cannot match a grid
                    cache[(a0, a1)] = self._region(Y, l_data, phi + 12 * a0, L, need_class=True)[0]
            return cache[(a0, a1)]

        whole = None
        if not ((s == 0 and trunc_lo) or (e == nrb_ and trunc_hi)) and (s, e) in hits:
            whole = self._region(Y, l_data, phi + 12 * s, e - s)[0]
            if whole is not None and whole[4] is not None:
                return [(s, e, whole)]
        # best[i] = (RBs explained by a clean QAM grid, RBs explained as unresolved, -segments, list), prefix s..i
        # candidate split points: run edges + RB boundaries where the power steps (different phones). Runs cut by the
        # window edge (mostly slices of wide allocations, rarely decodable) get only these; in-window runs that are
        # not fully explained get the full search over every RB boundary.
        rb = np.array([np.mean(np.abs(Y[:, phi + 12 * r: phi + 12 * r + 12]) ** 2) for r in range(s, e)])
        db = 10 * np.log10(rb + 1e-30)
        cuts = {s, e} | {s + k for k in range(1, e - s) if abs(db[k] - db[k - 1]) > self.STEP_DB}

        def dp(cut_set):
            best = {s: (0, 0, 0, [])}
            for i in sorted(cut_set)[1:]:
                cand = []
                for j in sorted(cut_set):
                    if j >= i or j not in best:
                        continue
                    r = test(j, i) if i - j <= 20 else None
                    c, uc, ns, lst = best[j]
                    if r is not None and r[4] is not None:
                        c += i - j
                    elif r is not None:
                        uc += i - j
                    cand.append((c, uc, ns - 1, lst + [(j, i, r)]))
                best[i] = max(cand, key=lambda t: (t[0], t[1], t[2]))
            return best

        best = dp(cuts)
        if best[e][0] < e - s and not (trunc_lo or trunc_hi) and len(cuts) < e - s + 1:
            best = dp(set(range(s, e + 1)))
        out = best[e][3]
        if whole is not None and best[e][0] == 0:
            return [(s, e, whole)]                     # one phone, DMRS fine but no grid fits: unresolved
        # merge neighbouring failed segments for display
        merged = []
        for seg in out:
            if merged and seg[2] is None and merged[-1][2] is None:
                merged[-1] = (merged[-1][0], seg[1], None)
            else:
                merged.append(seg)
        for a0, a1, r in merged:
            if r is None:
                if (a0 == s and trunc_lo) or (a1 == e and trunc_hi):
                    self.st['trunc'] += 1
                else:
                    self.st['nodmrs'] += 1
        return merged

    # ------------------------------------------------------------ diagnostics
    def _f(self, b):
        """Frequency (MHz) or offset (kHz) of kept bin b (sub-carrier b - 56 from the window centre)."""
        off = (b - 56) * 15e3
        return ('%.3f MHz' % ((self.f_center + off) / 1e6)) if self.f_center else ('%+.0f kHz' % (off / 1e3))

    def _diag(self, Y, P, row, binp, tones, rbp, lowp, hip, l_data):
        """One line per busy run of the current slot: where it is, how strong, and which test decided it."""
        phi, nrb = self.phi, self.nrb
        busy = rbp > 4
        if not busy.any():
            return
        names = {0: 'empty', 1: 'QPSK', 2: '16QAM', 3: '64QAM', 4: '256QAM', 5: 'unresolved', 6: 'PUCCH',
                 7: 'cut/no-DMRS', 8: 'sub-RB'}
        lines = []
        for s, e in self._runs(busy):
            b0, b1 = phi + 12 * s, phi + 12 * e
            snr = 10 * np.log10(np.mean(rbp[s:e]))
            verdict = '/'.join(sorted(set(names[int(v)] for v in row[s:e])))
            t = ' '.join(str(int(x)) for x in tones[s:e])
            # PUCCH metric and whole-run DMRS test, for the record
            pq = self._pucch_rbs(Y, np.arange(s, e))
            pqv = ' '.join('%.2f' % v for v in self._pq)
            L = e - s
            dm = '-'
            if L in VALID_L:
                M = 12 * L
                base_bank(M)
                cb, im1, ip1 = _bankc[M]
                Z = np.fft.ifft(Y[DMRS_SYM, b0:b1] * cb, axis=1)
                E = Z.real ** 2 + Z.imag ** 2
                pk = np.sort((E + E[:, im1] + E[:, ip1]).max(1) / (E.sum(1) + 1e-30))
                dm = '%.2f (next %.2f, need %.2f)' % (pk[-1], pk[-2], {12: 0.8, 24: 0.65}.get(M, 0.45))
            fl = ' '.join('%.1f' % self._flat(P[l, b0:b1]) for l in range(7))
            edge = (' | touches window edge, partial RB busy' if (s == 0 and lowp > 4) or (e == nrb and hip > 4)
                    else '')
            lines.append('  %s .. %s (%d RB, %.0f dB): verdict %s | busy tones/RB %s | PUCCH test %s (>%.2f = PUCCH)'
                         ' | DMRS sym3 %s | flatness per symbol %s%s'
                         % (self._f(b0), self._f(b1), L, snr, verdict, t, pqv, self.PUCCH_THR, dm, fl, edge))
        self.log('[why] slot %s, data symbols %s:\n' % (getattr(self, '_cur_slot', '?'), l_data) + '\n'.join(lines))

    # ------------------------------------------------------------ DMRS group pattern -> hopping / PCI
    def _u(self, slot, u):
        if self.uslot0 is None:
            self.uslot0 = slot
        k = slot - self.uslot0
        self.u_obs.setdefault(k, []).append(u)
        if len(self.u_obs) >= 60 and (len(self.u_obs) % 60 == 0):
            obs = {kk: max(set(vv), key=vv.count) for kk, vv in self.u_obs.items()}
            vals = list(obs.values())
            top = max(set(vals), key=vals.count)
            if vals.count(top) > 0.8 * len(vals):
                txt = ('DMRS: sequence group u = %d in %d of %d slots -> group hopping OFF; '
                       'PCI mod 30 = %d (if the cell uses delta_ss = 0)' % (top, vals.count(top), len(vals), top))
                key = ('off', top)
            else:
                cand = infer_pci(obs)
                n, pci, off = cand[0]
                n2 = cand[1][0]
                if n >= 0.8 * len(obs) and n > 1.5 * n2:
                    ns0 = (off - self.uslot0) % 20
                    txt = ('DMRS: group hopping ON; the hopping pattern of %d slots fits PCI %d (delta_ss = 0) '
                           '-> %d/%d slots consistent; slot numbering found (slot %d of the frame = sync slot %d mod 20)'
                           % (len(obs), pci, n, len(obs), 0, (-off) % 20))
                    key = ('on', pci)
                else:
                    txt = 'DMRS: group hopping ON, PCI not resolved yet (%d slots, best fit %d)' % (len(obs), n)
                    key = None
            if key is not None and key != self.pci_said:
                self.pci_said = key
                self.msg(txt)
                self.log('[dmrs] ' + txt)
            if len(self.u_obs) > 400:
                self.u_obs = {}
                self.uslot0 = None

    def _report(self):
        s = self.st
        nr = max(s['regions'], 1)
        parts = []
        for M in (4, 16, 64, 256):
            n = s['cls'][M]
            if n:
                mer = -10 * np.log10(np.mean(s['evm'][M]) + 1e-12)
                parts.append('%s %d%% (MER %.1f dB)' % (QAM_NAME[M], 100 * n / nr, mer))
        parts.append('unresolved %d%%' % (100 * s['cls'][None] / nr))
        sizes = ' '.join('%dRB:%d' % kv for kv in sorted(s['sizes'].items())) or 'n/a'
        self.log('[pusch] last %d slots: %d%% with activity | %d PUSCH allocations decoded: %s | sizes %s | '
                 'skipped: %d cut by the window edge, %d without a DMRS match | PUCCH RB-slots %d | '
                 'sub-RB (narrower than 1 RB) RB-slots %d | SRS symbols %d | '
                 'median DMRS SNR %.1f dB | busy slots skipped for CPU: %d'
                 % (s['slots'], 100 * s['busy'] / max(s['slots'], 1), s['regions'], ', '.join(parts), sizes,
                    s['trunc'], s['nodmrs'], s['pucch'], s['subrb'], s['srs'],
                    10 * np.log10(np.median(s['snr'])) if s['snr'] else float('nan'), s.get('skip', 0)))
