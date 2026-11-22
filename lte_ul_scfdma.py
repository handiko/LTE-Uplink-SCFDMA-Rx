#!/usr/bin/env python3
# -*- coding: utf-8 -*-

#
# SPDX-License-Identifier: GPL-3.0
#
# GNU Radio Python Flow Graph
# Title: LTE uplink SC-FDMA: PUSCH constellations (RTL-SDR, 9-RB window)
# Description: LTE uplink (SC-FDMA) with an RTL-SDR: a 1.7 MHz window inside the carrier, CP sync, RB grid, per-phone PUSCH allocations, blind DMRS, SC-FDMA de-spreading, QAM constellations, PUCCH/SRS, DMRS group hopping -> PCI. Stock blocks + 2 EPBs + Python Module.
# GNU Radio version: 3.10.10.0

from PyQt5 import Qt
from gnuradio import qtgui
from PyQt5 import QtCore
from gnuradio import blocks
from gnuradio import blocks, gr
from gnuradio import eng_notation
from gnuradio import fft
from gnuradio.fft import window
from gnuradio import filter
from gnuradio.filter import firdes
from gnuradio import gr
import sys
import signal
from PyQt5 import Qt
from argparse import ArgumentParser
from gnuradio.eng_arg import eng_float, intx
from gnuradio import gr, pdu
from gnuradio import soapy
import lte_ul_scfdma_dec as dec  # embedded python block
import lte_ul_scfdma_sync as sync  # embedded python block
import lte_ul_scfdma_ul as ul  # embedded python module
import sip



class lte_ul_scfdma(gr.top_block, Qt.QWidget):

    def __init__(self):
        gr.top_block.__init__(self, "LTE uplink SC-FDMA: PUSCH constellations (RTL-SDR, 9-RB window)", catch_exceptions=True)
        Qt.QWidget.__init__(self)
        self.setWindowTitle("LTE uplink SC-FDMA: PUSCH constellations (RTL-SDR, 9-RB window)")
        qtgui.util.check_set_qss()
        try:
            self.setWindowIcon(Qt.QIcon.fromTheme('gnuradio-grc'))
        except BaseException as exc:
            print(f"Qt GUI: Could not set Icon: {str(exc)}", file=sys.stderr)
        self.top_scroll_layout = Qt.QVBoxLayout()
        self.setLayout(self.top_scroll_layout)
        self.top_scroll = Qt.QScrollArea()
        self.top_scroll.setFrameStyle(Qt.QFrame.NoFrame)
        self.top_scroll_layout.addWidget(self.top_scroll)
        self.top_scroll.setWidgetResizable(True)
        self.top_widget = Qt.QWidget()
        self.top_scroll.setWidget(self.top_widget)
        self.top_layout = Qt.QVBoxLayout(self.top_widget)
        self.top_grid_layout = Qt.QGridLayout()
        self.top_layout.addLayout(self.top_grid_layout)

        self.settings = Qt.QSettings("GNU Radio", "lte_ul_scfdma")

        try:
            geometry = self.settings.value("geometry")
            if geometry:
                self.restoreGeometry(geometry)
        except BaseException as exc:
            print(f"Qt GUI: Could not restore geometry: {str(exc)}", file=sys.stderr)

        ##################################################
        # Variables
        ##################################################
        self.rtl_rate = rtl_rate = 2.4e6
        self.samp_rate = samp_rate = 1.92e6
        self.ppm = ppm = 34
        self.grid_zmin = grid_zmin = -40
        self.grid_zmax = grid_zmax = 10
        self.gain = gain = 30
        self.f_ul = f_ul = 832.70e6
        self.decode_every = decode_every = 1
        self.cpu_budget = cpu_budget = 0.5
        self.chan_taps = chan_taps = firdes.low_pass(1.0, rtl_rate, 900e3, 100e3, window.WIN_HAMMING)
        self.cfo_hz = cfo_hz = 0

        ##################################################
        # Blocks
        ##################################################

        self._ppm_tool_bar = Qt.QToolBar(self)
        self._ppm_tool_bar.addWidget(Qt.QLabel("RTL ppm" + ": "))
        self._ppm_line_edit = Qt.QLineEdit(str(self.ppm))
        self._ppm_tool_bar.addWidget(self._ppm_line_edit)
        self._ppm_line_edit.editingFinished.connect(
            lambda: self.set_ppm(eng_notation.str_to_num(str(self._ppm_line_edit.text()))))
        self.top_grid_layout.addWidget(self._ppm_tool_bar, 0, 1, 1, 1)
        for r in range(0, 1):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(1, 2):
            self.top_grid_layout.setColumnStretch(c, 1)
        self._gain_range = qtgui.Range(0, 49.6, 0.1, 30, 200)
        self._gain_win = qtgui.RangeWidget(self._gain_range, self.set_gain, "RTL gain [dB]", "counter_slider", float, QtCore.Qt.Horizontal)
        self.top_grid_layout.addWidget(self._gain_win, 0, 2, 1, 1)
        for r in range(0, 1):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(2, 3):
            self.top_grid_layout.setColumnStretch(c, 1)
        self._f_ul_tool_bar = Qt.QToolBar(self)
        self._f_ul_tool_bar.addWidget(Qt.QLabel("Window centre [Hz]" + ": "))
        self._f_ul_line_edit = Qt.QLineEdit(str(self.f_ul))
        self._f_ul_tool_bar.addWidget(self._f_ul_line_edit)
        self._f_ul_line_edit.editingFinished.connect(
            lambda: self.set_f_ul(eng_notation.str_to_num(str(self._f_ul_line_edit.text()))))
        self.top_grid_layout.addWidget(self._f_ul_tool_bar, 0, 0, 1, 1)
        for r in range(0, 1):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(0, 1):
            self.top_grid_layout.setColumnStretch(c, 1)
        self._cfo_hz_range = qtgui.Range(-5000, 5000, 50, 0, 200)
        self._cfo_hz_win = qtgui.RangeWidget(self._cfo_hz_range, self.set_cfo_hz, "Fine tune [Hz]", "counter_slider", float, QtCore.Qt.Horizontal)
        self.top_grid_layout.addWidget(self._cfo_hz_win, 0, 3, 1, 1)
        for r in range(0, 1):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(3, 4):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.v2s = blocks.vector_to_stream(gr.sizeof_gr_complex*1, 128)
        self.sync = sync.blk(lib=ul, verbose=True)
        self.sync.set_min_output_buffer(2048)
        self.spec = qtgui.freq_sink_c(
            2048, #size
            window.WIN_BLACKMAN_hARRIS, #wintype
            f_ul, #fc
            samp_rate, #bw
            "Uplink window (1.92 MS/s)", #name
            1,
            None # parent
        )
        self.spec.set_update_time(0.10)
        self.spec.set_y_axis((-110), 0)
        self.spec.set_y_label('Relative Gain', 'dB')
        self.spec.set_trigger_mode(qtgui.TRIG_MODE_FREE, 0.0, 0, "")
        self.spec.enable_autoscale(False)
        self.spec.enable_grid(True)
        self.spec.set_fft_average(0.1)
        self.spec.enable_axis_labels(True)
        self.spec.enable_control_panel(False)
        self.spec.set_fft_window_normalized(False)

        self.spec.disable_legend()


        labels = ['', '', '', '', '',
            '', '', '', '', '']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ["blue", "red", "green", "black", "cyan",
            "magenta", "yellow", "dark red", "dark green", "dark blue"]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.spec.set_line_label(i, "Data {0}".format(i))
            else:
                self.spec.set_line_label(i, labels[i])
            self.spec.set_line_width(i, widths[i])
            self.spec.set_line_color(i, colors[i])
            self.spec.set_line_alpha(i, alphas[i])

        self._spec_win = sip.wrapinstance(self.spec.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._spec_win, 1, 0, 1, 2)
        for r in range(1, 2):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(0, 2):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.s2v = blocks.stream_to_vector(gr.sizeof_gr_complex*1, 112)
        self.s2v.set_min_output_buffer(16384)
        self.rtl = None
        dev = 'driver=rtlsdr'
        stream_args = 'bufflen=16384'
        tune_args = ['']
        settings = ['']

        def _set_rtl_gain_mode(channel, agc):
            self.rtl.set_gain_mode(channel, agc)
            if not agc:
                  self.rtl.set_gain(channel, self._rtl_gain_value)
        self.set_rtl_gain_mode = _set_rtl_gain_mode

        def _set_rtl_gain(channel, name, gain):
            self._rtl_gain_value = gain
            if not self.rtl.get_gain_mode(channel):
                self.rtl.set_gain(channel, gain)
        self.set_rtl_gain = _set_rtl_gain

        def _set_rtl_bias(bias):
            if 'biastee' in self._rtl_setting_keys:
                self.rtl.write_setting('biastee', bias)
        self.set_rtl_bias = _set_rtl_bias

        self.rtl = soapy.source(dev, "fc32", 1, "",
                                  stream_args, tune_args, settings)

        self._rtl_setting_keys = [a.key for a in self.rtl.get_setting_info()]

        self.rtl.set_sample_rate(0, rtl_rate)
        self.rtl.set_frequency(0, f_ul)
        self.rtl.set_frequency_correction(0, ppm)
        self.set_rtl_bias(bool(False))
        self._rtl_gain_value = gain
        self.set_rtl_gain_mode(0, bool(False))
        self.set_rtl_gain(0, 'TUNER', gain)
        self.rs = filter.rational_resampler_ccc(
                interpolation=4,
                decimation=5,
                taps=[],
                fractional_bw=0.45)
        self.rs.set_min_output_buffer(2097152)
        self.ofdm_fft = fft.fft_vcc(128, True, window.rectangular(128), True, 1)
        self.mdbg = blocks.message_debug(True, gr.log_levels.info)
        self.m2str = pdu.pdu_to_tagged_stream(gr.types.float_t, 'packet_len')
        self.keep112 = blocks.keep_m_in_n(gr.sizeof_gr_complex, 112, 128, 8)
        self.gras = qtgui.time_raster_sink_f(
            (112 * 1400),
            280,
            112,
            [],
            [],
            "Resource grid: 112 sub-carriers x 280 symbols (20 ms every 0.2 s)",
            1,
            None
        )

        self.gras.set_update_time(0.10)
        self.gras.set_intensity_range(grid_zmin, grid_zmax)
        self.gras.enable_grid(False)
        self.gras.enable_axis_labels(True)
        self.gras.set_x_label("sub-carrier")
        self.gras.set_x_range(-56.0, 56.0)
        self.gras.set_y_label("SC-FDMA symbol")
        self.gras.set_y_range(0.0, 280.0)

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        colors = [2, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.gras.set_line_label(i, "Data {0}".format(i))
            else:
                self.gras.set_line_label(i, labels[i])
            self.gras.set_color_map(i, colors[i])
            self.gras.set_line_alpha(i, alphas[i])

        self._gras_win = sip.wrapinstance(self.gras.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._gras_win, 2, 0, 1, 1)
        for r in range(2, 3):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(0, 1):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.gmag = blocks.complex_to_mag_squared(1)
        self.gdec = blocks.keep_m_in_n(gr.sizeof_gr_complex, (280 * 112), (2800 * 112), 0)
        self.gdb = blocks.nlog10_ff(10, 1, 0)
        self.dec = dec.blk(lib=ul, decode_every=decode_every, cpu_budget=cpu_budget, f_center=f_ul, diag=True, verbose=True)
        self.dcb = filter.dc_blocker_cc(4096, True)
        self.cq64 = qtgui.const_sink_c(
            2000, #size
            "PUSCH: 64QAM", #name
            0, #number of inputs
            None # parent
        )
        self.cq64.set_update_time(0.10)
        self.cq64.set_y_axis((-1.6), 1.6)
        self.cq64.set_x_axis((-1.6), 1.6)
        self.cq64.set_trigger_mode(qtgui.TRIG_MODE_FREE, qtgui.TRIG_SLOPE_POS, 0.0, 0, "")
        self.cq64.enable_autoscale(False)
        self.cq64.enable_grid(True)
        self.cq64.enable_axis_labels(True)

        self.cq64.disable_legend()

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ["blue", "red", "green", "black", "cyan",
            "magenta", "yellow", "dark red", "dark green", "dark blue"]
        styles = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        markers = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.cq64.set_line_label(i, "Data {0}".format(i))
            else:
                self.cq64.set_line_label(i, labels[i])
            self.cq64.set_line_width(i, widths[i])
            self.cq64.set_line_color(i, colors[i])
            self.cq64.set_line_style(i, styles[i])
            self.cq64.set_line_marker(i, markers[i])
            self.cq64.set_line_alpha(i, alphas[i])

        self._cq64_win = sip.wrapinstance(self.cq64.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._cq64_win, 2, 3, 1, 1)
        for r in range(2, 3):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(3, 4):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.cq4 = qtgui.const_sink_c(
            2000, #size
            "PUSCH: QPSK", #name
            0, #number of inputs
            None # parent
        )
        self.cq4.set_update_time(0.10)
        self.cq4.set_y_axis((-1.6), 1.6)
        self.cq4.set_x_axis((-1.6), 1.6)
        self.cq4.set_trigger_mode(qtgui.TRIG_MODE_FREE, qtgui.TRIG_SLOPE_POS, 0.0, 0, "")
        self.cq4.enable_autoscale(False)
        self.cq4.enable_grid(True)
        self.cq4.enable_axis_labels(True)

        self.cq4.disable_legend()

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ["blue", "red", "green", "black", "cyan",
            "magenta", "yellow", "dark red", "dark green", "dark blue"]
        styles = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        markers = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.cq4.set_line_label(i, "Data {0}".format(i))
            else:
                self.cq4.set_line_label(i, labels[i])
            self.cq4.set_line_width(i, widths[i])
            self.cq4.set_line_color(i, colors[i])
            self.cq4.set_line_style(i, styles[i])
            self.cq4.set_line_marker(i, markers[i])
            self.cq4.set_line_alpha(i, alphas[i])

        self._cq4_win = sip.wrapinstance(self.cq4.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._cq4_win, 2, 1, 1, 1)
        for r in range(2, 3):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(1, 2):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.cq256 = qtgui.const_sink_c(
            2000, #size
            "PUSCH: 256QAM", #name
            0, #number of inputs
            None # parent
        )
        self.cq256.set_update_time(0.10)
        self.cq256.set_y_axis((-1.6), 1.6)
        self.cq256.set_x_axis((-1.6), 1.6)
        self.cq256.set_trigger_mode(qtgui.TRIG_MODE_FREE, qtgui.TRIG_SLOPE_POS, 0.0, 0, "")
        self.cq256.enable_autoscale(False)
        self.cq256.enable_grid(True)
        self.cq256.enable_axis_labels(True)

        self.cq256.disable_legend()

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ["blue", "red", "green", "black", "cyan",
            "magenta", "yellow", "dark red", "dark green", "dark blue"]
        styles = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        markers = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.cq256.set_line_label(i, "Data {0}".format(i))
            else:
                self.cq256.set_line_label(i, labels[i])
            self.cq256.set_line_width(i, widths[i])
            self.cq256.set_line_color(i, colors[i])
            self.cq256.set_line_style(i, styles[i])
            self.cq256.set_line_marker(i, markers[i])
            self.cq256.set_line_alpha(i, alphas[i])

        self._cq256_win = sip.wrapinstance(self.cq256.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._cq256_win, 3, 1, 1, 1)
        for r in range(3, 4):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(1, 2):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.cq16 = qtgui.const_sink_c(
            2000, #size
            "PUSCH: 16QAM", #name
            0, #number of inputs
            None # parent
        )
        self.cq16.set_update_time(0.10)
        self.cq16.set_y_axis((-1.6), 1.6)
        self.cq16.set_x_axis((-1.6), 1.6)
        self.cq16.set_trigger_mode(qtgui.TRIG_MODE_FREE, qtgui.TRIG_SLOPE_POS, 0.0, 0, "")
        self.cq16.enable_autoscale(False)
        self.cq16.enable_grid(True)
        self.cq16.enable_axis_labels(True)

        self.cq16.disable_legend()

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ["blue", "red", "green", "black", "cyan",
            "magenta", "yellow", "dark red", "dark green", "dark blue"]
        styles = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        markers = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.cq16.set_line_label(i, "Data {0}".format(i))
            else:
                self.cq16.set_line_label(i, labels[i])
            self.cq16.set_line_width(i, widths[i])
            self.cq16.set_line_color(i, colors[i])
            self.cq16.set_line_style(i, styles[i])
            self.cq16.set_line_marker(i, markers[i])
            self.cq16.set_line_alpha(i, alphas[i])

        self._cq16_win = sip.wrapinstance(self.cq16.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._cq16_win, 2, 2, 1, 1)
        for r in range(2, 3):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(2, 3):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.coth = qtgui.const_sink_c(
            2000, #size
            "PUSCH: unresolved (DMRS ok, no clean grid)", #name
            0, #number of inputs
            None # parent
        )
        self.coth.set_update_time(0.10)
        self.coth.set_y_axis((-1.6), 1.6)
        self.coth.set_x_axis((-1.6), 1.6)
        self.coth.set_trigger_mode(qtgui.TRIG_MODE_FREE, qtgui.TRIG_SLOPE_POS, 0.0, 0, "")
        self.coth.enable_autoscale(False)
        self.coth.enable_grid(True)
        self.coth.enable_axis_labels(True)

        self.coth.disable_legend()

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ["blue", "red", "green", "black", "cyan",
            "magenta", "yellow", "dark red", "dark green", "dark blue"]
        styles = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        markers = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.coth.set_line_label(i, "Data {0}".format(i))
            else:
                self.coth.set_line_label(i, labels[i])
            self.coth.set_line_width(i, widths[i])
            self.coth.set_line_color(i, colors[i])
            self.coth.set_line_style(i, styles[i])
            self.coth.set_line_marker(i, markers[i])
            self.coth.set_line_alpha(i, alphas[i])

        self._coth_win = sip.wrapinstance(self.coth.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._coth_win, 3, 2, 1, 1)
        for r in range(3, 4):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(2, 3):
            self.top_grid_layout.setColumnStretch(c, 1)
        self.chan = filter.freq_xlating_fft_filter_ccc(1, chan_taps, cfo_hz, rtl_rate)
        self.chan.set_nthreads(1)
        self.chan.declare_sample_delay(0)
        self.aras = qtgui.time_raster_sink_f(
            1000,
            100,
            180,
            [],
            [],
            "PUSCH map: 20 slots x 9 RBs per row (one decoded frame)   0 empty 1 QPSK 2 16QAM 3 64QAM 4 256QAM 5 unresolved 6 PUCCH 7 cut/other 8 sub-RB",
            1,
            None
        )

        self.aras.set_update_time(0.10)
        self.aras.set_intensity_range(0, 8)
        self.aras.enable_grid(False)
        self.aras.enable_axis_labels(True)
        self.aras.set_x_label("slot (9 RBs each)")
        self.aras.set_x_range(0.0, 20.0)
        self.aras.set_y_label("decoded frames")
        self.aras.set_y_range(0.0, 100.0)

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        colors = [0, 0, 0, 0, 0,
            0, 0, 0, 0, 0]
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]

        for i in range(1):
            if len(labels[i]) == 0:
                self.aras.set_line_label(i, "Data {0}".format(i))
            else:
                self.aras.set_line_label(i, labels[i])
            self.aras.set_color_map(i, colors[i])
            self.aras.set_line_alpha(i, alphas[i])

        self._aras_win = sip.wrapinstance(self.aras.qwidget(), Qt.QWidget)
        self.top_grid_layout.addWidget(self._aras_win, 1, 2, 1, 2)
        for r in range(1, 2):
            self.top_grid_layout.setRowStretch(r, 1)
        for c in range(2, 4):
            self.top_grid_layout.setColumnStretch(c, 1)


        ##################################################
        # Connections
        ##################################################
        self.msg_connect((self.dec, 'other'), (self.coth, 'in'))
        self.msg_connect((self.dec, 'qam16'), (self.cq16, 'in'))
        self.msg_connect((self.dec, 'qam256'), (self.cq256, 'in'))
        self.msg_connect((self.dec, 'qpsk'), (self.cq4, 'in'))
        self.msg_connect((self.dec, 'qam64'), (self.cq64, 'in'))
        self.msg_connect((self.dec, 'allocmap'), (self.m2str, 'pdus'))
        self.msg_connect((self.dec, 'text'), (self.mdbg, 'print'))
        self.msg_connect((self.dec, 'sync_ctrl'), (self.sync, 'ctrl'))
        self.connect((self.chan, 0), (self.rs, 0))
        self.connect((self.dcb, 0), (self.chan, 0))
        self.connect((self.gdb, 0), (self.gras, 0))
        self.connect((self.gdec, 0), (self.gmag, 0))
        self.connect((self.gmag, 0), (self.gdb, 0))
        self.connect((self.keep112, 0), (self.gdec, 0))
        self.connect((self.keep112, 0), (self.s2v, 0))
        self.connect((self.m2str, 0), (self.aras, 0))
        self.connect((self.ofdm_fft, 0), (self.v2s, 0))
        self.connect((self.rs, 0), (self.spec, 0))
        self.connect((self.rs, 0), (self.sync, 0))
        self.connect((self.rtl, 0), (self.dcb, 0))
        self.connect((self.s2v, 0), (self.dec, 0))
        self.connect((self.sync, 0), (self.ofdm_fft, 0))
        self.connect((self.v2s, 0), (self.keep112, 0))


    def closeEvent(self, event):
        self.settings = Qt.QSettings("GNU Radio", "lte_ul_scfdma")
        self.settings.setValue("geometry", self.saveGeometry())
        self.stop()
        self.wait()

        event.accept()

    def get_rtl_rate(self):
        return self.rtl_rate

    def set_rtl_rate(self, rtl_rate):
        self.rtl_rate = rtl_rate
        self.set_chan_taps(firdes.low_pass(1.0, self.rtl_rate, 900e3, 100e3, window.WIN_HAMMING))
        self.rtl.set_sample_rate(0, self.rtl_rate)

    def get_samp_rate(self):
        return self.samp_rate

    def set_samp_rate(self, samp_rate):
        self.samp_rate = samp_rate
        self.spec.set_frequency_range(self.f_ul, self.samp_rate)

    def get_ppm(self):
        return self.ppm

    def set_ppm(self, ppm):
        self.ppm = ppm
        Qt.QMetaObject.invokeMethod(self._ppm_line_edit, "setText", Qt.Q_ARG("QString", eng_notation.num_to_str(self.ppm)))
        self.rtl.set_frequency_correction(0, self.ppm)

    def get_grid_zmin(self):
        return self.grid_zmin

    def set_grid_zmin(self, grid_zmin):
        self.grid_zmin = grid_zmin

    def get_grid_zmax(self):
        return self.grid_zmax

    def set_grid_zmax(self, grid_zmax):
        self.grid_zmax = grid_zmax

    def get_gain(self):
        return self.gain

    def set_gain(self, gain):
        self.gain = gain
        self.set_rtl_gain(0, 'TUNER', self.gain)

    def get_f_ul(self):
        return self.f_ul

    def set_f_ul(self, f_ul):
        self.f_ul = f_ul
        Qt.QMetaObject.invokeMethod(self._f_ul_line_edit, "setText", Qt.Q_ARG("QString", eng_notation.num_to_str(self.f_ul)))
        self.rtl.set_frequency(0, self.f_ul)
        self.spec.set_frequency_range(self.f_ul, self.samp_rate)

    def get_decode_every(self):
        return self.decode_every

    def set_decode_every(self, decode_every):
        self.decode_every = decode_every

    def get_cpu_budget(self):
        return self.cpu_budget

    def set_cpu_budget(self, cpu_budget):
        self.cpu_budget = cpu_budget

    def get_chan_taps(self):
        return self.chan_taps

    def set_chan_taps(self, chan_taps):
        self.chan_taps = chan_taps
        self.chan.set_taps(self.chan_taps)

    def get_cfo_hz(self):
        return self.cfo_hz

    def set_cfo_hz(self, cfo_hz):
        self.cfo_hz = cfo_hz
        self.chan.set_center_freq(self.cfo_hz)




def main(top_block_cls=lte_ul_scfdma, options=None):

    qapp = Qt.QApplication(sys.argv)

    tb = top_block_cls()

    tb.start()

    tb.show()

    def sig_handler(sig=None, frame=None):
        tb.stop()
        tb.wait()

        Qt.QApplication.quit()

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    timer = Qt.QTimer()
    timer.start(500)
    timer.timeout.connect(lambda: None)

    qapp.exec_()

if __name__ == '__main__':
    main()
