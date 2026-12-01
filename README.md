# Eavesdropping on the Phones' Side of the Conversation: LTE Uplink Constellations with an RTL-SDR

*Every LTE cell is a two-way conversation. The tower's half is easy to find: it never stops talking, it announces its name every 5 ms, and my downlink receiver has already read it. The phones' half sits 45 MHz lower and is a mess of short, overlapping bursts, each from a different handset with its own clock, its own power and its own slice of spectrum, and nothing anywhere to say where a burst starts. This is the story of `lte_ul_scfdma.grc`, the flowgraph that takes a 1.7 MHz keyhole view of that mess and turns individual phones' transmissions into clean QPSK, 16-QAM and 64-QAM constellations. It covers how it started, how every block works, what went wrong on the way, and what my screenshots from three uplink carriers in Indonesia actually show, starting with the best result so far: Experiment 1, Telkomsel's uplink at 881.30 MHz.*

[Code Repo Here](https://github.com/handiko/LTE-Uplink-SCFDMA-Rx)

![](ss.png)

---

## Why I did this

It started with a Gqrx screenshot at 832 MHz that didn't look like anything I'd decoded before. Instead of the solid, always-on block of a downlink carrier, the waterfall was full of horizontal dashes: short bursts that started and stopped at random, with edges that kept landing on the same few frequencies. Next to them was one narrow strip, about 190 kHz wide, that never switched off.

That turned out to be the **uplink of an LTE Band 5 carrier**: phones near me sending data to the tower. In Indonesia Band 5 is 824–835 MHz up and 869–880 MHz down, most likely XLSmart (the former Smartfren network). The dashes were phones' data bursts, and the steady strip was the control channel that all connected phones share at the edge of the carrier.

My downlink flowgraph, `lte_mib_qam.grc`, shows how the tower picks a modulation for each user. The uplink is the other side of the same decision: the tower also tells every phone how to transmit back, and a phone near the tower gets told to use 64-QAM while a phone in a basement gets QPSK. I wanted to see that from my desk, with the same toolkit as always: a Windows laptop, radioconda, an RTL-SDR, stock GNU Radio blocks wherever possible, and Python only where GNU Radio has nothing that fits.

The uplink is a much harder target than the downlink, for reasons Part 2 explains. So this whole experiment is about one question: **with no help from the tower, how much can a receiver work out about phones it has never met, from a window narrower than many of their transmissions?**

- **Parts 1 to 3** explain the signal: where the uplink lives, why it's harder than the downlink, and how a phone builds its signal (SC-FDMA).
- **Parts 4 to 6** follow the samples through the stock front end and the Sync block.
- **Parts 7 to 12** are the decoder: learning the window, separating phones, the reference signal, demodulation, the classifier, and how the phones give away their cell's identity.
- **Part 13** is about sharing out the CPU.
- **Part 14** is how I tested all of it before pointing it at a real tower.
- **Part 15** is the journey: what went wrong on air, and what I changed.
- **Parts 16 and 17** read my screenshots: Gqrx first, then the flowgraph. Both start with **Experiment 1** (Telkomsel, 881.30 MHz), the reference result that the other experiments are compared with.
- **Part 18** explains the console.

DSP and LTE words show up (resource block, DMRS, Zadoff-Chu, MMSE, MER…). I explain each one the first time. Where I'm interpreting a picture rather than reading a number, I say how sure I am.

---

## What I used

- **RTL-SDR dongle** (R820T), ppm correction 34, gain 30–40 dB (30 dB was enough for Experiment 1; weak sites need 35–40).
- **A small antenna** for the 800–900 MHz bands, indoors.
- **Windows laptop** with **radioconda** (GNU Radio 3.10.9): stock blocks, two Embedded Python Blocks, and one Python Module holding the maths (numpy only).
- **3GPP TS 36.211**, section 5: the LTE uplink physical layer.
- **srsRAN 4G**, as an independent LTE implementation. Its phone-side code generated the test signals that every part of this decoder was checked against (Part 14).
- My downlink receiver **`lte_mib_qam.grc`**, to read each cell's MIB (its bandwidth) and PCI before going to its uplink.

The files:

- **lte_ul_scfdma.grc**: the flowgraph. The Python Module and both Python blocks are inside it.
- **lte_ul_scfdma_explained.md**: the technical note, with every threshold and test result.
- **lte_ul_pe_\*.svg**: the eleven figures in this document, drawn as signal-flow diagrams and plots in the same style as my other write-ups. Keep them in the same folder.
- **lte_mib_qam_plain_english.md**: the downlink story. This document refers to it for the QAM classifier, which the two receivers share.

---

## The rule I followed

As always:

> Put each operation in a stock block if one exists. Use an Embedded Python Block (EPB) only for what GNU Radio cannot do natively.

![Fig. 1: The whole receiver: RTL-SDR, stock front end and FFT blocks, the Sync and Decoder Python blocks, the shared module, the displays, and the message loop from the decoder back to the sync block](lte_ul_pe_big_picture.svg)

Plain boxes are stock blocks; double-bordered boxes are my two Python blocks; a dashed frame groups the symbols that one GRC block implements (the Freq Xlating FFT Filter is a mixer followed by a low-pass filter, for example); boxes with a little screen icon are displays. Solid arrows carry samples, with a slash marking the vector width; dashed arrows carry messages.

Stock blocks tune, remove the dongle's DC spike, filter, resample, run the FFT, pick out 112 FFT bins and draw everything. The two Python blocks do what no stock block can:

- **Python block 1 (Sync)** finds the slot timing and the frequency offset in a signal that has no sync signal at all, tracks them, and cuts the stream into SC-FDMA symbols with their prefixes removed.
- **Python block 2 (Decoder)** works out the resource-block grid and the symbol order by itself, separates the phones in every slot, identifies each one's reference signal, undoes the SC-FDMA spreading, sorts the result into constellations, and works out which cell the phones belong to.

Like the downlink receiver, there's a **dashed arrow running backwards**, from the decoder to the sync block. Here it carries a different message: "what you call symbol 0 is really symbol j". Part 7 explains why the Sync block can't know that by itself.

---

## Part 1: where the phones talk, and the keyhole I look through

![Fig. 2: An LTE uplink carrier: 50 resource blocks with PUCCH at both edges and phones' allocations in between, three window positions, and one slot as the decoder sees it](lte_ul_pe_carrier.svg)

### Two halves, 45 MHz apart

LTE in Bands 5 and 8 is **FDD** (frequency-division duplex): the tower transmits on one frequency, the phones on another, both at once. In both bands the phones' frequency is exactly **45 MHz below** the tower's. So once my downlink receiver has found a cell, I know where its phones are:

- Telkomsel's **930.0 MHz** cell (Band 8) → its uplink is centred on **885.0 MHz** (Experiment 1);
- Band 5 at **874.0 MHz** → **829.0 MHz** (Experiment 2);
- the cell at **945.2 MHz** downlink (Band 8) → **900.2 MHz** (Experiment 3).

The MIB from the downlink also gives the bandwidth. All three are 10 MHz carriers (the Band 5 one isn't confirmed yet): **50 resource blocks** of 180 kHz each (a **resource block**, RB, is 12 sub-carriers 15 kHz apart), 9 MHz of signal with 0.5 MHz of guard band on each side.

### What sits where

- **PUCCH**, the uplink control channel, lives in the **outermost resource blocks at both edges** of the carrier. Every connected phone uses it to say "got your packet" (ACK/NACK), to report how good its signal is, and to ask for permission to send. Many phones share the same RB at once, each with its own code, so it looks almost continuous. That's the steady 190 kHz strip from my first Gqrx screenshot.
- **PUSCH**, the uplink shared channel, fills everything in between. That's the phones' data. The tower grants each phone a **contiguous run of resource blocks** for one millisecond at a time, and tells it exactly which modulation to use. Those are the dashes in the waterfall.

### The keyhole

An RTL-SDR captures about 2 MHz. I keep **112 sub-carriers, 1.68 MHz**: **9 complete resource blocks** plus a few spare sub-carriers. That's 9 of the carrier's 50 RBs.

In the downlink that was fine: everything a phone needs to find the cell sits in the middle 72 sub-carriers. The uplink has no such middle. Worse, to undo a phone's spreading (Part 3) I need **all** of its sub-carriers. A phone whose allocation runs past my window edge is lost; it gets map value 7, "cut".

So where I put the window matters more than anything else in this receiver. Part 15 tells how I found out the hard way: at the centre of a lightly loaded carrier, the tower hands out allocations wider than my whole window. At the **edges**, small allocations crowd in next to the PUCCH. Experiment 1 is the clearest proof: a window on the lower edge of Telkomsel's carrier, PUCCH in its first column, and the busiest decoding I've seen. The rule I ended up with:

> **Window centre = carrier edge ± 0.81 MHz.** That gives 9 complete RBs with the PUCCH RB inside. To move inward, step by multiples of 0.18 MHz. Never put the always-busy PUCCH RB just *outside* the window: then the partial RB at the edge is always busy, and the decoder treats every allocation touching that edge as cut.

---

## Part 2: why the uplink is so much harder than the downlink

My downlink receiver had a lot of help. The uplink offers almost none:

| | Downlink (tower → phones) | Uplink (phones → tower) |
|---|---|---|
| **Sync signal** | PSS and SSS every 5 ms | **none** |
| **Reference signals** | CRS everywhere, always on, known from the cell ID | a **DMRS** inside each phone's own burst, only while it transmits, and I don't know which of 30 sequence groups it uses |
| **Who's transmitting** | one tower, one clock, one power level | **many phones**, each with its own frequency error, timing and power |
| **Where things are** | announced in the control channel (partly visible) | announced to each phone in the downlink control channel, which I can't read |
| **Activity** | continuous | **bursts**, some slots completely empty |
| **Centre sub-carrier** | empty on purpose (a gift for the RTL's DC spike) | used; and every sub-carrier is shifted by **7.5 kHz** |

So the receiver has to do everything blind: find timing in a signal with no sync, find the RB boundaries, find where each phone starts and stops, guess its reference sequence, and only then demodulate.

### What can't be decoded at all

I settled this before writing any code:

- **What the phones are sending.** Each phone's data is scrambled with its own temporary ID (its RNTI), and on top of that it's encrypted. Even with every symbol perfectly demodulated, the bits mean nothing to me, and they're someone's. I wouldn't try.
- **System information.** The cell's settings travel in the downlink, not here.

What *can* be seen: **how** each phone transmits. Its modulation and signal quality, the size and position of its allocation, the control channel, the sounding signals, and (Part 12) the identity of the cell it's talking to. Constellations, not content.

---

## Part 3: SC-FDMA, the phones' version of OFDM

![Fig. 3: How a phone builds its SC-FDMA signal, the seven symbols of a slot with the DMRS in symbol 3, and the uplink's half-sub-carrier shift](lte_ul_pe_scfdma.svg)

### One extra step

The tower uses plain **OFDM**: one QAM symbol on each sub-carrier, an inverse FFT, a cyclic prefix, send. OFDM has one weakness: its signal has occasional tall peaks, and an amplifier that has to handle them without distortion wastes power. A tower plugged into the mains doesn't care. A phone running on a battery does.

So phones add one step in front, a **DFT of size M**, where M = 12 × the number of RBs they've been granted:

1. take 12·L QAM symbols (36 for a 3-RB phone);
2. run a DFT over them, which smears every symbol across all M outputs;
3. put those M values on the phone's own sub-carriers, zeros everywhere else;
4. inverse FFT and cyclic prefix, exactly like OFDM.

The result behaves like a single carrier (hence the name **SC-FDMA**, single-carrier FDMA): the peaks stay low. LTE calls step 2 **transform precoding**; I call it spreading.

### Why that matters to me

After my FFT, each of a phone's M sub-carriers is a blend of all M of its symbols. On its own it looks like Gaussian noise: the normalised 4th moment of those bins comes out at 1.99 in simulation, which is the value for pure noise. Only an **inverse DFT of exactly the right size, over exactly the right sub-carriers**, turns them back into a QAM grid. Get the start or the size wrong by one RB and the grid never appears.

That's the heart of the problem. In the downlink I could classify each resource block on its own. In the uplink I first have to know where each phone begins and ends.

### The slot

At 1.92 MS/s (the sample rate of LTE's narrowest carrier) everything lands on round numbers:

- one SC-FDMA symbol = **128 samples**, so a 128-point FFT gives bins exactly 15 kHz apart;
- each symbol has a **cyclic prefix** (a copy of its own end, against echoes): **10 samples** for symbol 0, **9** for symbols 1–6;
- 7 symbols make a **slot**: 7 × 128 + 64 = **960 samples = 0.5 ms**; 2 slots make a 1 ms **subframe**, 20 slots a 10 ms **frame**.

Within each phone's allocation, **symbol 3 of every slot is its DMRS** (demodulation reference signal): a known sequence instead of data. It's the only thing I can measure the phone's channel from. And in some subframes the very last symbol carries an **SRS** (sounding reference signal) instead: a comb on every other sub-carrier that lets the tower measure the phone's channel across a wide band. Phones then leave that symbol out of their data.

### The 7.5 kHz twist

Uplink sub-carriers sit **half-way between** where downlink sub-carriers would be: shifted by 7.5 kHz, half a sub-carrier. One side effect: there's no sub-carrier exactly at the centre, so nothing is left empty for the RTL's DC spike to land on. That's why this flowgraph has a stock **DC Blocker** where the downlink one had none.

The shift doesn't need its own block either. Part 5 shows how the Sync block measures it as part of the frequency offset and removes it for free.

---

## Part 4: the front end, all stock blocks

![Fig. 4: Front-end amplitude response before and after the fix: the old filter settings lost 2, 5 and 8 dB at 800, 825 and 840 kHz](lte_ul_pe_frontend.svg)

Five stock blocks prepare the signal:

1. **Soapy RTLSDR Source** at the window centre, **2.4 MS/s**, ppm 34, manual gain, no AGC.
2. **DC Blocker**, length 4096, long form: a notch about 1 kHz wide that removes the dongle's DC spike. In the uplink that spike would sit on real data.
3. **Frequency Xlating FFT Filter**: a low-pass of **900 kHz with a 100 kHz transition** (Hamming), still at 2.4 MS/s. Its "Fine tune" slider normally stays at 0; the Sync block finds the frequency itself.
4. **Rational Resampler**, × 4 ÷ 5, **fractional bandwidth 0.45**: 2.4 MS/s becomes **1.92 MS/s**. Its output buffer is set to 2 million samples, so the Python blocks can pause for a moment without the dongle overflowing.
5. **Frequency Sink**: the spectrum display of the window.

**No AGC.** The downlink receiver had one. Here traffic comes in bursts, and an AGC would pump up the noise in every quiet gap and then slam down when a phone starts. Nothing downstream needs a fixed level: every test is relative to the measured noise floor.

**Why 2.4 MS/s first?** The dongle's own anti-alias filter rolls off near the edge of whatever rate it runs at. At 2.4 MS/s that's beyond ±1.2 MHz, comfortably outside the ±840 kHz I keep.

**The edge-RB fix.** My first version used a 850/150 kHz filter and the resampler's default bandwidth of 0.4. Each looked fine on its own. Together they lost **2.1, 5.1 and 7.9 dB at 800, 825 and 840 kHz**, which is exactly the outermost resource block on each side, where the small, decodable phones live (next to the PUCCH). Narrow bursts next to the Band 5 PUCCH strip only started decoding after I widened the filter on air. I then measured the whole chain in GNU Radio and opened up the resampler too. Now it's flat within 0.2 dB out to ±840 kHz. The diagram's curves are computed from the same filter design formulas GNU Radio uses, and they reproduce those losses.

---

## Part 5: Python block 1, the Sync: finding a beat in a signal that has none

![Fig. 5: The cyclic-prefix correlation folded over the 960-sample slot shows seven peaks; the frequency offset including the 7.5 kHz shift comes from their phase](lte_ul_pe_sync.svg)

### Using the prefix as a beat

There's no PSS in the uplink, but every symbol of every phone carries a cyclic prefix: a copy of its last 9 or 10 samples, placed in front. So if I multiply the signal by a copy of itself delayed by 128 samples, the product lines up and adds up at each prefix, and is random mush everywhere else.

One slot is far too noisy for that, and phones only transmit now and then. So the Sync block **folds**: it takes 60 slots (30 ms), cuts them into 960-sample pieces, and adds them on top of each other. Wherever a prefix sits, the bumps line up; everything else averages away. The diagram's curve is computed exactly that way, on a simulated bursty window at 15 dB SNR: seven clean peaks.

It then scores all 960 starting positions by how much correlation the seven prefix positions collect, and locks if:

- the peaks hold at least **15 %** of the energy, and
- they're at least **3 times** stronger than the positions half-way between prefixes.

If not, it prints `[sync] searching…`, drops half of what it's collected, and tries again. No phone activity, no lock: the uplink can be completely silent at night.

### What the peaks can't say

The seven peaks are 137–138 samples apart. The only thing that makes symbol 0 different is that its prefix is one sample longer, and in noise that hardly shows. So the Sync block knows **where the symbol boundaries are, but not which one starts the slot**. In my simulation it locked 137 samples away from the true slot start: on a real boundary, but the wrong one.

That's not a bug; there just isn't enough information here. The decoder sorts it out later by finding the DMRS (Part 7).

### Frequency, and the 7.5 kHz for free

A frequency error makes the copy 128 samples later turn by a fixed angle. So the **phase** of the summed peaks measures how far the sub-carriers sit from the FFT bins, modulo 15 kHz.

Here the uplink's quirk becomes a gift. Because of the 7.5 kHz shift, each prefix is the *negated* end of its symbol, so the measurement automatically includes the shift. In the simulation: the RTL's error was +1234 Hz, plus +7500 Hz for the shift, = +8734 Hz, which wraps (modulo 15 kHz) to −6266 Hz. The Sync block measured **−6269 Hz**. One continuous de-rotation by that amount puts every sub-carrier exactly on an FFT bin.

What the prefix can't see is a whole 15 kHz step: that would look the same. It leaves a fixed phase jump between symbols, which the decoder removes per symbol later (Part 10).

### Staying locked

Every 20 slots the Sync block re-measures the correlation at −3 to +3 samples around each prefix:

- **timing:** it moves towards the strongest offset with a loop gain of 0.5 (sub-sample interpolation, then whole samples);
- **frequency:** it corrects 0.3 × the measured error, but never more than **500 Hz** at once, so one bad measurement can't throw it off.

It needs a correlation quality above 0.1 to update at all. I tested it with +4 and −3 ppm of simulated clock error on top of everything else.

### What it sends on

For every slot, **7 vectors of 128 samples**, with the prefixes removed. Each FFT window starts **4 samples inside its prefix** rather than right at its end. Phones arrive slightly spread in time (they're at different distances, and the tower only roughly aligns them), and starting a little early means a late phone's symbol doesn't spill into the next window. The first vector of each slot carries a tag with two numbers: an **epoch** (which lock or re-alignment this is) and a slot counter.

---

## Part 6: FFT and 112 bins, stock again

Four stock blocks turn each 128-sample symbol into numbers per sub-carrier:

1. **FFT**, 128 points, with shift: 128 bins, 15 kHz apart.
2. **Vector to Stream → Keep M in N** (keep 112 of 128, offset 8) **→ Stream to Vector**: bins 8 to 119, sub-carriers −56 to +55 around the window centre, ±840 kHz. The Stream to Vector block has 16,384 vectors of buffer (about 1.2 s), more slack for the decoder.

Why 112? 9 RBs are 108 sub-carriers. The grid of the carrier's RBs could sit anywhere relative to my window, so 4 spare sub-carriers guarantee that 9 complete RBs fit whatever the alignment (if I place the window right: Part 7).

A branch of the same stream feeds the **resource-grid display**: another Keep M in N passes 40 slots out of every 400 (20 ms of every 200 ms, so the display doesn't eat the CPU), then magnitude squared, dB, and a Time Raster.

---

## Part 7: the decoder learns its window

![Fig. 6: The decoder votes on the RB grid phase from allocation edges, finds which symbol holds the DMRS, and asks the Sync block to move its slot grid](lte_ul_pe_learn.svg)

The decoder starts knowing nothing about the window. Before it can demodulate a single phone it has to learn three things.

### The noise floor

It keeps the average power of every sub-carrier over the last 400 slots. Most of the time most sub-carriers are idle, so the 10th percentile of each sub-carrier's history is a good estimate of noise, and the median of those across sub-carriers ignores the few that are always busy (PUCCH). One correction factor (÷ 0.55, because the 10th percentile of averaged noise sits below its mean) gives **N0**. A sub-carrier is **busy** in a slot if its power is more than **4 × N0**, 6 dB above the noise.

### The resource-block grid

Phones always start and stop on resource-block boundaries, every 12 sub-carriers, but I don't know where those boundaries fall in my window. So for every busy run at least 12 sub-carriers wide, the decoder notes where its edges fall, **modulo 12**, and votes. After 40 votes, if one position has at least half of them, that's the **grid phase φ**.

With φ = 2, for example, the window holds (112 − 2) ÷ 12 = 9 complete RBs, plus 2 sub-carriers below and 2 above that belong to neighbouring RBs. If φ comes out larger than 4, fewer than 9 complete RBs fit, and the fix is to retune by ((φ + 4) mod 12 − 6) × 15 kHz.

### Which symbol is the DMRS

Now the problem Part 5 left behind: the Sync block found the symbol boundaries, but not which one is symbol 0.

The decoder collects **60 busy slots**. In each, it takes every run of busy RBs (on the grid it just found) and tests **all 7 symbols** against LTE's DMRS sequences (Part 9). A run counts only if **exactly one** of its 7 symbols matches:

- in a PUSCH burst only the DMRS symbol matches, so it votes for one position;
- PUCCH matches in most of its symbols, so it votes for nothing and drops out by itself.

The winning position needs at least 8 votes and twice the runner-up. In practice it's lopsided: 14–68 against 0–1, both on air and in simulation.

### The message loop

If the DMRS shows up in, say, what the Sync block calls symbol 6, the true symbol 0 is the Sync block's symbol (3 − 6) mod 7 = 4. The decoder sends that number, **j = 4**, as a message from its `sync_ctrl` port to the Sync block's `ctrl` port. The Sync block moves its slot grid forward by 960 − 549 = 411 samples (549 is where symbol 4 starts), adds one to its epoch, and from then on every slot starts at the real symbol 0.

GNU Radio allows this backwards connection because message connections can form loops; sample streams can't.

Two lessons from the journey are built into this loop:

- **Patience.** Between the Sync block and the decoder sit the resampler's buffer and the Stream to Vector buffer, so the decoder runs about **a second behind**. An early version asked for a shift, then kept seeing old, un-moved slots, concluded the shift hadn't happened, and asked again. The shifts piled up. Now it asks once and waits until slots with the new epoch number arrive; then it searches again to verify.
- **A health check.** Once locked, it counts how many in-window bursts match a DMRS. If fewer than 5 % of 400 do, either the lock is wrong or nothing here is decodable. It prints `[health]` and starts learning again. This came from an intermediate version whose map at 881.3 MHz was almost entirely 7: I suspected it had locked wrongly and kept going.

---

## Part 8: every slot, who's who

![Fig. 7: The DMRS search: the right sequence collapses into a few taps, all 30 groups compared, the chirp-slice trap, and splitting a busy run into phones](lte_ul_pe_dmrs.svg)

Once locked, the decoder goes through every busy slot (or as many as the CPU allows: Part 13). It works in resource blocks now: 9 of them, each 12 sub-carriers.

### Sorting the RBs

1. **Occupied:** an RB whose average power is more than 4 × N0.
2. **Narrower than an RB:** an occupied RB with 6 or fewer busy sub-carriers. That's not LTE PUSCH or PUCCH; it looks more like NB-IoT's single-tone or 3-tone uplink. Map value **8**, not demodulated.
3. **PUCCH:** in PUCCH every symbol is a cyclically shifted copy of the same 12-long sequence, so against the right one of 30 sequences every symbol collapses into a few taps. The decoder tests all six non-DMRS symbols; if on average more than 72 % of the energy sits in the top 3 taps, it's PUCCH. Map value **6**. (PUSCH measures at most 0.69 on this test, PUCCH mostly 0.74–0.95.) A 1-RB PUSCH burst only does this in symbol 3, which is why symbol 3 is left out.
4. **Cut by the window edge:** if a run of occupied RBs touches the edge of the window *and* the partial RB beyond the edge is busy too, the phone continues outside and can't be de-spread. Map value **7**.
5. **SRS:** if the last symbol carries a comb (every other sub-carrier much stronger than its neighbours), the slot's symbol 6 is left out of the data. Each allocation also checks its own symbol 6: if it's empty, comb-like or far too strong, it's dropped.

### Splitting a run into phones

What's left are runs of neighbouring occupied RBs. A run might be one phone, or two or three phones side by side with no gap between them. The tower packs them tightly.

The decoder's approach (the `_partition` step) is driven by the DMRS:

1. **Pre-screen:** for every allowed allocation size, one batched FFT tests every possible start position for a DMRS match. LTE only allows sizes made of 2s, 3s and 5s (1, 2, 3, 4, 5, 6, 8, 9… RBs), because the phone's DFT must be cheap.
2. **Whole run first:** if the whole run's DMRS matches one sequence and its data lands on a QAM grid, it's one phone. Done.
3. **Otherwise, search:** try splitting the run into allowed sizes, and pick the split that explains the most RBs with clean QAM grids (then the most RBs with at least a DMRS match, then the fewest pieces). Cuts are tried where the power steps by more than 1 dB between neighbouring RBs (two phones rarely arrive at exactly the same strength); if that doesn't explain everything, and the run doesn't touch a window edge, at every RB boundary.

### The chirp-slice trap

This cost me a bug. The DMRS of a wide phone is a **chirp**: a tone whose frequency rises steadily across the allocation. Cut a 3-RB slice out of a 6-RB phone's DMRS and it still looks like a chirp, and it matches the 3-RB sequence of the same group. In the diagram, all four possible slices match with metrics of 0.64–0.80, far above the 0.45 threshold.

So a DMRS match alone can't prove that a piece is a whole phone. The fix: **every piece must also de-spread into a clean QAM grid**. A slice can't: it holds only part of each of the phone's symbols, so it de-spreads into Gaussian noise (4th moment near 2). A piece is accepted if a grid fits, or, for pieces of 3 RBs or more, if its DMRS match is very strong (≥ 0.8) and its 4th moment shows it isn't Gaussian. Those are shown as "unresolved": probably a real phone too weak for its grid.

---

## Part 9: the DMRS, a phone's fingerprint and its ruler

### Thirty families of sequences

A phone's DMRS isn't random. It's taken from a fixed set of **base sequences**:

- for 1 and 2 RBs (12 and 24 values), LTE lists 30 sequences in tables (I copied them from srsRAN);
- from 3 RBs up, they're **Zadoff-Chu** sequences: constant amplitude, phase rising quadratically. From 6 RBs up, each of the 30 groups has two variants.

Which group a phone uses is set by the cell (Part 12), but I don't know it in advance. So the decoder tries all 30.

### The test

Multiply symbol 3 by the complex conjugate of a candidate sequence and run an inverse FFT:

- with **the right sequence**, the sequence cancels out and what's left is the phone's **channel**: its delay and echoes, plus the cyclic shift the phone was told to use. That's a few taps; nearly all the energy lands in 2 or 3 of them.
- with **a wrong sequence**, the energy spreads all over.

The **metric** is the energy in the best 3 neighbouring taps divided by the total. In the diagram (a simulated 3-RB phone) the right group scores 0.85 and the best wrong one 0.30. To be accepted, the winner must clear a threshold (0.8 for 1 RB, 0.65 for 2 RBs, 0.45 from 3 RBs up: short sequences are easier to match by chance) and beat the runner-up by 0.25 (0.05 for 1–2 RBs, where the tables are less distinct).

### The channel estimate

The winning sequence also gives me the channel on every sub-carrier of the allocation. The decoder removes its linear phase slope (the delay and cyclic shift), smooths across 3, 5 or 7 neighbouring sub-carriers depending on the allocation size, and puts the slope back. What the smoothing removed is mostly noise, which gives the **noise level**. The ratio of the two is the **DMRS SNR** the `[pusch]` line reports.

---

## Part 10: from noise-like bins to a QAM grid

![Fig. 8: The demodulation chain on a simulated 16-QAM phone: noise-like bins, MMSE equalisation, the inverse DFT that reveals a grid, and the per-symbol phase fix; the 4th-moment values](lte_ul_pe_demod.svg)

For each phone the decoder now has its allocation, its channel and its noise level. Four steps follow, all shown in the diagram on a simulated 16-QAM phone at about 22 dB:

1. **MMSE equaliser.** Divide each sub-carrier by the channel, but carefully: where the channel is weak, plain division would blow up the noise, so the minimum-mean-square-error version holds back in proportion to the noise level, and a small correction undoes the bias that introduces. The result still looks like a cloud: the symbols are still spread.
2. **Inverse DFT of size M** (times √M to keep the scale): this undoes the phone's spreading. Now a grid appears, but each of the 6 data symbols is turned by its own angle.
3. **Per-symbol phase fix.** Each symbol is turned for two reasons: what's left of the phone's own frequency error, and the whole-15-kHz steps the Sync block can't see (Part 5). The decoder first uses the **4th power** trick (raising a square QAM grid to the 4th power wipes out the data and leaves 4 × the phase), then two rounds of **decision-directed** correction: slice to the nearest grid point, measure the remaining angle, correct. For those decisions it guesses QPSK or 16-QAM from the 4th moment.
4. **Classifier** (next part).

The **normalised 4th moment**, m4 = mean(|z|⁴) ÷ mean(|z|²)², is a cheap "what am I looking at" number used throughout:

| What | m4 |
|---|---|
| QPSK | 1.00 |
| 16-QAM | 1.32 |
| 64-QAM | 1.39 |
| Gaussian noise, a slice of a wider phone, or two phones mixed | 1.98 |

Below 1.16 the phase fix assumes QPSK; above 1.7 (for a piece of a run) or 1.85 (for a whole run) it isn't one phone's QAM, and the piece is rejected.

One limitation that doesn't matter here: a square QAM grid looks the same after a quarter turn, so the phase fix can't tell which corner is which. For a constellation plot that's irrelevant. For decoding bits it would matter, but I'm not decoding bits.

---

## Part 11: the classifier, borrowed from the downlink

The classifier is the same one as in `lte_mib_qam.grc`; its plain-English explanation (Part 12 there) goes through it with pictures. In short:

- scale to unit power, fit one complex gain to the nearest grid points, measure the mean squared error;
- compare that error with what a random cloud would score on the same grid (the grid's "floor");
- try **QPSK, 16-QAM, 64-QAM, 256-QAM in that order** and accept the first one that fits much better than chance: 0.35, 0.40, 0.65 and 0.40 times the floor. Smallest first, because a denser grid always fits a little better;
- nothing fits: **unresolved**.

64-QAM is accepted down to about 20 dB **MER** (modulation error ratio: average symbol power ÷ average error power; higher is cleaner). 256-QAM needs about 28 dB, which an RTL-SDR rarely reaches; that code path exists but hasn't been tested on air.

There's no rank-2 MIMO puzzle here as in the downlink: LTE phones almost always transmit from one antenna. So in the uplink, "unresolved" usually means a weak phone, two phones overlapping (from neighbouring cells, for example), or something I haven't modelled.

---

## Part 12: the phones give away their cell

![Fig. 9: DMRS sequence group per slot for PCI 114 with group hopping off and on; the CPU budget as a credit bucket](lte_ul_pe_pci_budget.svg)

Every phone in a cell derives its DMRS sequence group **u** from the cell's **PCI** (physical cell ID). So the u values the decoder finds aren't random: they're a fingerprint of the cell. There are two cases:

- **Group hopping off:** every phone uses the same group in every slot: **u = PCI mod 30**. For Telkomsel's PCI 389 that's 29; for the 945.2 MHz cell (PCI 114), 24. (This assumes the cell's extra offset Δss is 0, the usual setting.)
- **Group hopping on:** u jumps around from slot to slot in a pseudo-random pattern. The pattern comes from a Gold sequence seeded by floor(PCI ÷ 30), shifted by PCI mod 30, and it repeats every frame (20 slots).

After 60 decoded slots the decoder checks: if one u shows up in more than 80 % of slots, hopping is off and it reports u. Otherwise it tries all 17 possible seeds × 20 possible slot offsets, and if one fits at least 80 % of slots (and 1.5 times better than the next), it reports **the PCI and the slot numbering inside the radio frame**, from the uplink alone, without ever hearing the tower.

In simulation it recovered PCI 389 that way, with hopping on, and u = 11 for PCI 101 with hopping off. On air it's **not confirmed yet**: in Experiment 1 (881.30 MHz) the `DMRS:` line should say u = 29 or PCI 389, and at 903.89 MHz u = 24 or PCI 114. I haven't sent either line back yet.

It's a nice cross-check for the whole receiver. A wrong u means I've decoded a phone of a different cell, or the receiver is fooling itself.

---

## Part 13: sharing out the CPU

Python is slow. On a busy carrier, the full decode (partitioning, DMRS search, de-spreading, classifying) takes longer than real time. So not every busy slot can be decoded.

My first answer was a fixed rule: decode one frame in eight. On air that wasted most of the CPU on quiet cells and missed the occasional burst. The current version uses a **credit bucket** (lower half of the diagram):

- every slot, busy or not, earns 0.5 ms × `cpu_budget` of decoding time (with the default 0.5, a quarter of a millisecond);
- the bucket is capped at 0.3 s, so a quiet spell can't save up for ever;
- a busy slot is decoded only while there's credit left, and its real CPU time is subtracted afterwards;
- skipped slots are counted in the `[pusch]` line.

So on average the decoder never uses more than half of real time, but a burst after a pause gets decoded completely. In simulation with light traffic, this decoded **403** allocations where the fixed rule decoded 59. On a fully loaded carrier (97 % of slots busy) it manages about **1 busy slot in 5**. That's the Python limit. On a fast PC, set `cpu_budget` to 0.8.

`decode_every` still exists (decode 1 frame in N), but leave it at 1 and let the budget decide.

---

## Part 14: testing it before trusting it

I didn't want to point this at a tower and argue with myself about whether a cloud of dots was a bug or physics. So before any on-air run, every part was checked against signals with a known answer.

- **The phones:** a small C program linked against **srsRAN 4G**'s physical-layer library, which is an independent LTE implementation. It encodes real LTE uplink subframes the way a phone would: PUSCH with chosen sizes and modulations, PUCCH formats 1a and 2, SRS, group hopping on or off. It writes one file per phone plus a log of what each phone sent when. (Two things in srsRAN needed fixing for this: frequency hopping had to be disabled explicitly, and the data size for shortened SRS subframes had to be recomputed.)
- **The air:** a Python script gives each phone its own power (−12 to +6 dB), delay (0–2 µs), frequency error (±150 Hz) and an echo, adds them up, then does to the sum everything an RTL-SDR does: tuning error, clock error in ppm, phase noise, a DC spike, noise, 8-bit samples, and starting in the middle of a subframe.
- **The scoring:** another script emulates the stock front end, runs the decoder, and scores every phone in every slot against the log.

| Test | What happened |
|---|---|
| **Scenario 1:** top 8 RBs, PCI 389, hopping on, SRS, 4 PUCCH phones, 30 dB | Phones decoded: 3-RB 16-QAM 111 of 116 slots, 2-RB 64-QAM 102 of 116 (misses below 20 dB), 1-RB QPSK 116/116, 5-RB QPSK 145/145, 4-RB 64-QAM 136/136. Modulation right on 100 % of detections, **no false ones**. PCI 389 recovered. |
| **Scenario 2:** mid-carrier, PCI 101, hopping off, 22 dB, −4.2 kHz offset, +4 ppm clock | QPSK and 16-QAM phones 100 %. Two weak 64-QAM phones found 88 % and 100 % of the time and correctly shown as unresolved. u = 11 (= 101 mod 30). The message loop moved the slot grid correctly. No false detections. |
| Two cells overlapping (PCI 389 + 101) | Lock holds. About 40 % of bursts become no-DMRS or unresolved: two phones on the same sub-carriers can't be separated with one antenna. |
| Light traffic (PCI 114) | 403 allocations decoded with the CPU budget, 59 with the old fixed rule. u = 24. |
| Fully loaded (97 % busy) | About 1 busy slot in 5 decoded at budget 0.5. |

Scenario 2 found a real bug: the message loop's arithmetic had the wrong sign. It's now j = (3 − i) mod 7.

---

## Part 15: the journey, or what the air taught me

The simulation was clean. The air wasn't. Here's what happened, in order.

1. **The first screenshots (832 MHz).** Bursts with edges on a 180 kHz grid, plus a steady strip at 833.3–833.5 MHz: the Band 5 uplink, with PUCCH in its top RB. I put the window just below that edge, centred at 832.75 MHz (later 832.70).
2. **Merged phones.** In simulation, neighbouring phones looked like one wide burst. That led to the DMRS-driven split search (Part 8).
3. **Chirp slices.** The split search then happily cut wide phones into pieces whose DMRS matched. Pieces now have to pass the QAM test too.
4. **Short phones, strict margins.** The runner-up margin of 0.25 was too strict for 1-RB phones (only 30 short table sequences, some quite similar). It's 0.05 for 1–2 RBs.
5. **Empty symbol 6.** In SRS subframes, phones leave their last symbol empty, and feeding that emptiness into the de-spreading ruined the grid. Symbol 6 is now checked per allocation.
6. **The sign error** in the message loop (scenario 2).
7. **CPU.** Vectorised tracking, a cheaper slicer and phase fix, the batched DMRS pre-screen, fewer split points.
8. **On air: the edge RBs.** Bursts next to the Band 5 PUCCH didn't decode until I widened the filter in GRC. The front end was eating the outer 2–8 dB (Part 4). Fixed: wider filter, resampler bandwidth 0.45. After that, the long narrowband bursts at 832.70 MHz decoded as **clean 16-QAM**.
9. **Diagnostics.** I added the `[why]` and `[learn]` lines and the "narrower than one RB" detector, so I could see why a burst was or wasn't decoded.
10. **On air: the centre of the 945.2 MHz cell.** I first tuned the window to the carrier's centre, 900.2 MHz. Nothing decoded: nearly every burst was wider than the window. That was the wrong spot to pick, not a receiver problem.
11. **On air: the edge of the same cell.** At **903.89 MHz** (RBs 41–49) I got **clean 16-QAM and 64-QAM**, about 22–25 dB MER judging from the plot. That's where the edge rule (Part 1) came from.
12. **On air: an almost all-7 map at 881.3 MHz** (Telkomsel), with an intermediate version that had a loosened test in its learner. I suspected a wrong lock and replaced the learner with the DMRS search (Part 7), plus the health check.
13. **The new learner, too eager.** It kept re-requesting the shift during GNU Radio's one-second latency. Now it waits for the new epoch.
14. **On air: too few decodes.** The fixed "1 frame in 8" rule was replaced by the CPU budget, and the plots stopped waiting for 600 symbols before their first refresh.
15. **On air: Telkomsel again, with the current version.** At **881.30 MHz** (RBs 0–8, PUCCH in the first column) the receiver produced the densest map so far and clean QPSK, 16-QAM and 64-QAM at the same time. The same frequency that gave the all-7 map in step 12 now works, which also confirms that step 12 was the learner, not the location. (I saw more decodes at 881.30 than at 881.31 MHz; both give the same RB grid, so I put that down to traffic varying from minute to minute.) This is **Experiment 1** in the next two parts.

---

## Part 16: what Gqrx showed

![](gqrx.png)
![Fig. 10: The three uplink carriers as Experiments 1–3: what Gqrx showed in each, and which windows I ran](lte_ul_pe_onair.svg)

Before the flowgraph, Gqrx. A 2.4 MHz Gqrx view with fine FFT resolution is the best way to choose a window: it shows where the PUCCH is, which RBs are busy, and how wide the bursts are. All frequencies below are read off the screenshots (650 pixels per MHz on my screen), so treat them as ±5 kHz.

### Experiment 1: Telkomsel at 881.29 MHz (Screenshot_2819)

The uplink of Telkomsel's 930.0 MHz cell (PCI 389, 10 MHz), so 880.50–889.50 MHz. Gqrx was tuned to 881.29 MHz, gain 30 dB, and the view shows the carrier's bottom 11 RBs:

| What | Where (MHz) | RB |
|---|---|---|
| **PUCCH strip**, continuous, sometimes much stronger (yellow) for a while | 880.50–880.68 | 0 |
| A lighter, textured block next to it | 880.68–880.86 | 1 |
| A quiet gap | 880.86–881.04 | 2 |
| Bursts | 881.04–881.22 | 3 |
| **Dense traffic**: many bursts of all widths, edges at 881.40, 881.58, 881.76, 881.94, 882.11 and 882.30 | from 881.22 up | 4 and up |

Every edge falls on the 180 kHz grid counted from 880.50 MHz, within a pixel or two. That's what makes this carrier so easy to aim at: the grid, the PUCCH and the edge are all visible in one screenshot. The window **881.30 MHz** covers RBs 0–8 (880.50–882.12) exactly.

An earlier look at the same carrier from another location (Screenshot_2707, gain at Gqrx's maximum of 49.6 dB) showed the same layout: PUCCH in RB 0, bursts in RB 1, 3-RB bursts in RBs 6–8, more from RB 9 up, and a narrow line at 880.27 MHz just below the carrier. The difference is level: 30 dB was plenty for Experiment 1.

### Experiment 2: Band 5 at 832.5 MHz (Screenshot_2695, 2696, 2697)

- **The PUCCH strip, 833.31–833.50 MHz**, bright and continuous in all three. That's the carrier's top RB (RB 49 if the top edge is 833.50 MHz).
- **A weaker band just below it, about 833.14–833.32 MHz** (RB 48). Lighter, with gaps. My best guess is a second PUCCH RB with fewer users on it (medium-low confidence). It's too narrow to be the random-access slot phones use for their first contact, which is 6 RBs wide.
- **Busy PUSCH below that**, ending at about 833.14 MHz in one shot and 832.96 MHz in another: the top RBs next to PUCCH come and go, as the scheduler hands them out.
- **2695 is a quiet moment:** the spectrum line (which shows one instant, no averaging) is almost flat, while the waterfall shows the history.

This is the carrier where my window at **832.70 MHz** (RBs 41–49, PUCCH included) decoded long narrowband bursts as clean 16-QAM.

### Experiment 3: the 945.2 MHz cell at 898.0 MHz (Screenshot_2717)

- **A long, strong burst in RB 10, 897.50–897.68 MHz**: exactly one resource block wide, lasting a large part of the waterfall.
- **A narrow line at about 897.63 MHz** inside that RB, which carries on after the burst ends. I don't know what it is. A spur from the laptop or the dongle is as likely as anything (low confidence).
- **Many thin horizontal lines across the whole 2 MHz view**: wide allocations, each lasting a millisecond or two.

A 1-RB burst that lasts that long fits a phone with a steady trickle of data, like a voice call (VoLTE) on a fixed schedule. That's a guess (low confidence). The window **897.77 MHz** (RBs 7–15) would put it in the middle of the window.

### Experiment 3: the 945.2 MHz cell at 903.3 MHz (Screenshot_2714)

- **A steady signal across RBs 37–39 (902.36–902.90 MHz)**, on for the whole waterfall. RB 39 is about 15 dB stronger than RBs 37–38, and the whole block has a fine vertical comb texture.
- **Bursts of many widths from about 903.07 to 904.16 MHz.**
- A slight rise near 904.5 MHz: the PUCCH at the top edge, weak here.

What the steady signal is remains open. Candidates: a phone with a persistent allocation, PUCCH configured away from the edge, a sounding signal, or something that isn't this cell at all. The comb texture hints at a periodic structure in frequency, which SRS and PUCCH both have, but I can't tell from a waterfall (low confidence). The flowgraph's `[why]` line names the test that decides each burst, and that's what will settle it.

---

## Part 17: what the flowgraph showed

![Fig. 11: How to read the PUSCH map and the resource-grid raster, using Experiment 1 (Telkomsel, 881.30 MHz): the map cells read off the screenshot, what each RB column held, and a sketch of the resource grid](lte_ul_pe_screens.svg)

Five flowgraph screenshots: one from Experiment 1, four from three window positions in Experiment 3. First, how to read the displays; then Experiment 1 in detail, because it shows every kind of pattern the displays can produce.

### The displays

**Spectrum** (top left): the 1.92 MHz window, flat in the middle, falling off sharply beyond ±0.9 MHz. That flat top is the edge-RB fix at work.

**PUSCH map** (top right): the decoder's verdict, one coloured cell per RB per decoded slot. Each row holds **20 decoded slots × 9 RBs**; the x-axis numbers count slots in the row, and within each slot the 9 columns are the window's RBs from lowest to highest frequency. The colours, sampled from the map's own scale bar:

| Value | Colour | Meaning |
|---|---|---|
| 0 | dark teal | empty: below the busy line (6 dB above noise) |
| 1 | teal | QPSK |
| 2 | bright cyan | 16-QAM |
| 3 | light green | 64-QAM |
| 4 | yellow | 256-QAM |
| 5 | orange | unresolved: DMRS fine, no clean grid |
| 6 | red | passed the PUCCH test |
| 7 | pink | cut by the window edge, or no DMRS match |
| 8 | white | narrower than one RB |

QPSK's teal is close to the empty background, so a QPSK cell is easy to miss at a glance; the QPSK constellation plot is the better place to see them.

One subtlety the title hides. It says "one decoded frame", but the decoder only writes a row entry for **busy slots it actually decoded**: quiet slots and slots skipped for CPU leave no trace. So a row is exactly one 10 ms radio frame only when every slot is busy and every one gets decoded. Most of the time a row is simply "the next 20 decoded slots", and the x position is not a time within a frame. The map also only keeps the last 100 rows, while each constellation plot keeps its last 2000 points: a plot can still show 64-QAM after the map has scrolled past the last 64-QAM cell.

**Resource grid** (bottom left): the power of all 112 sub-carriers for 280 consecutive symbols (20 ms), refreshed every 0.2 s. Black is strong, light grey is noise. Every 12 sub-carriers make one RB; at 881.30 MHz the axis runs from 880.46 MHz (sub-carrier −56) to 882.13 MHz (+55). The contrast depends on the RTL gain, because this branch has no AGC: if everything is black or washed out, move `grid_zmin` and `grid_zmax` together.

**Constellations**: one plot per class, each holding the last 2000 points. They only change when a new phone of that class is decoded, so they stay full long after the map has moved on. A single dot at the centre means that plot hasn't received anything yet.

**How to use them together:** the resource grid shows what's on the air, the map shows what the decoder made of it, and when the two disagree (a strong black block in the grid, nothing decoded on the map) the `[why]` line for that frequency names the test that rejected it.

### Experiment 1: Telkomsel, 881.30 MHz, RBs 0–8 (Screenshot_2825)

The best uplink capture so far. All the numbers about the map below come from reading its 100 × 180 cells off the screenshot and matching each one to the scale bar (Fig. 11a and 11a2), so they're measurements of what was on my screen, not impressions.

**The spectrum** is flat from about 880.46 to 882.13 MHz and falls off sharply outside: the window holds exactly the 9 RBs I aimed for.

**The PUSCH map.** About 89 % of the cells are empty (dark teal). Of the busy ones:

| Verdict | Share of busy cells |
|---|---|
| unresolved (orange) | 29 % |
| cut / no DMRS (pink) | 28 % |
| PUCCH (red) | 26 % |
| QPSK / 16-QAM (teal / cyan) | 11 % |
| narrower than one RB (white) | 7 % |

That sounds unimpressive until you look at it per RB column (Fig. 11a2), which is where the map really talks:

- **RB 0 (880.50 MHz): red.** It's the PUCCH RB, and it passes the PUCCH test in 17 % of decoded slots. In Gqrx the PUCCH strip looks solid, but per slot it's often below the 6 dB busy line: many short, weak reports rather than one loud signal.
- **RB 1: rarely busy** (3 %), occasionally PUCCH-like.
- **RB 2: empty** in 99.6 % of slots. That's the quiet gap Gqrx showed at 880.86–881.04 MHz, measured independently by the decoder.
- **RB 3: small bursts**, 5 % of slots passing the PUCCH test. Either PUCCH resources reach this far in (the format 1 region can extend inward from the edge), or 1-RB data bursts are sneaking past the test, whose margin is thin (data scores up to 0.69, the threshold is 0.72). Medium-low confidence either way; a `[why]` line on 881.04–881.22 MHz will tell.
- **RBs 4–8: the data.** Busy in 9–22 % of slots, with QPSK decodes, unresolved, cut and a few narrower-than-RB cells. The decodes are mostly single RBs.
- **One recurring phone:** orange bars exactly **4 RBs wide**, at RBs 4–7 or 5–8, appear 66 times. A 4-RB allocation whose DMRS matches but whose data never fits a grid: a weak phone, a 64-QAM phone just under the 20 dB line, or two phones from neighbouring cells on the same RBs (my guess, low-medium confidence).
- **Pink in RB 8**, the top column: allocations that continue past the window's top edge (RB 9 and up was busy in Gqrx too).

**The resource grid** (sketched in Fig. 11b with the positions measured from the screenshot):

- **A dark block in RB 0**, sub-carriers about −53 to −42, lasting about 140 symbols (about 10 ms), busy in most but not all of them. A strong nearby phone on the PUCCH: the same yellow patch Gqrx showed at 880.50–880.68 MHz.
- **Short black dashes** scattered over RBs 3–8, one symbol tall and a few to a dozen sub-carriers long: small bursts, and the DMRS rows of weak phones (a DMRS has the same power on every sub-carrier, so it stands out as an even line while the data symbols around it look speckled).
- **A uniform dark strip along the bottom edge**: start-up or not-yet-filled rows, not a signal.

**The constellations:**

- **QPSK**: four very tight clusters. Judging by cluster size against their spacing, roughly 25 dB MER or better (medium confidence; the `[pusch]` line prints the real figure).
- **16-QAM**: a clean 4 × 4 grid with a handful of stray points, typically from the phase tracker at the start of a burst.
- **64-QAM**: a recognisable 8 × 8 grid, fuzzier than the others, around 20–21 dB, right at the classifier's acceptance edge. Some 64-QAM bursts are therefore probably landing in "unresolved" instead.
- **256-QAM**: empty.
- **Unresolved**: a dense cloud with a visible gap along the horizontal axis, so not pure noise: probably the recurring 4-RB phone and other borderline cases.

**What Experiment 1 shows:** with PUCCH in the first column and the window on the carrier edge, the scheduler fills the next few RBs with small allocations, and those are exactly what a 9-RB keyhole can decode. It's the edge rule from Part 1, in its best form. Still missing from this run: the `DMRS:` line (u = 29 or PCI 389) and a `[why]` block on one of the orange 4-RB bars.

### Experiment 3a: 903.89 MHz, RBs 41–49 (Screenshot_2712 and 2713)

- **16-QAM and 64-QAM**, both clean: 16 and 64 tight clusters, the 64-QAM grid clearly 8 × 8. From the cluster size relative to their spacing I'd put the 64-QAM at roughly 22–25 dB MER (medium confidence; the `[pusch]` line prints the real number).
- **QPSK, 256-QAM and unresolved are empty** (one dot at the centre).
- **The map is mostly teal**, with short pink lines (wider bursts, cut) and a few white cells (narrower than one RB). Few phones were transmitting in these 9 RBs, and the ones that did were mostly wider than the window.
- **The resource grid** (2713) shows a faint dark band across the whole width near the top: a weak phone with a wide allocation, several symbols long. A few short dark lines on the left are smaller bursts.
- **The dark-grey slab** in the lower half of 2712's grid isn't a signal. It's rows the raster hadn't filled yet: its blank buffer reads 0 dB, which is dark on a −40…+10 dB scale. The constellations in 2712 and 2713 are identical point for point, so the two shots were taken close together, and 2712 soon after starting (medium confidence).

### Experiment 3b: 902.99 MHz, RBs 36–44 (Screenshot_2715)

- **The cleanest 64-QAM of all the shots**: very tight clusters, a perfect 8 × 8. Until this shot 902.99 MHz was only a suggestion; now it's confirmed to work.
- **QPSK and 16-QAM are empty** in this shot.
- **The map is mostly pink (7) against teal**, with two short red stripes (PUCCH test passed) at fixed positions in the row, and a few white cells. Away from the edge, most bursts are wider than the window, as expected.
- **The resource grid** has a few short dark bursts on the left and **one thin line across the whole width**, a single symbol with energy everywhere. A wideband SRS in a subframe's last symbol looks exactly like that (medium confidence).
- **The spectrum is flat**: the steady RB 37–39 signal from Gqrx isn't visible in this shot. It may simply not have been on at that moment.

### Experiment 3c: about 903.2 MHz (Screenshot_2716)

I read the window centre off the spectrum axis as about 903.2 MHz, so this is probably the handover's suggested 903.17 MHz (RBs 37–45), with the steady RB 37–39 signal at the lower edge.

- **All three plots have points: QPSK, 16-QAM and 64-QAM.** QPSK and 16-QAM are crisp; 64-QAM is visibly fuzzier, from weaker phones, probably near 20 dB. The unresolved plot has a scatter of points too.
- **The spectrum** shows a gentle hump around 902.75–902.9 MHz: RB 39, the strongest part of the steady signal.
- **The resource grid** has a block of dark columns near the left edge, busy in many rows with short gaps: that's the steady signal, intermittent at the scale of single symbols. In the bottom rows a wider dark patch appears with lighter vertical lines through it, which again suggests a comb-like structure.
- **The map is the busiest of the Experiment 3 shots**: lots of pink, a few teal and cyan cells (the QPSK and 16-QAM decodes), white cells, and a few things worth a closer look:
  - **vertical stripes**, entries in the same position of every row, including a red one (PUCCH test passed). If the steady signal keeps every slot busy, and the CPU keeps up, rows really are consecutive 10 ms frames here, and a stripe is something that repeats every 10 ms. Periodic PUCCH reports or SRS would do exactly that (my guess, low-medium confidence);
  - **a tall pink block** covering a whole slot group or two for a few dozen rows: one phone wider than the window, transmitting in the same slot of every row for a while;
  - **one thin pink row** across half the map: a single burst covering the whole window for several milliseconds.

**What this says about the steady signal (an open question):** its RBs mostly came out as 7, with occasional 6 (the PUCCH test). That's consistent with something PUCCH-like or comb-like touching the window edge, but it isn't conclusive. The `[why]` lines at 903.17 and 897.77 MHz will settle it: they print, for each busy run, its frequency, strength, busy tones per RB, PUCCH score, DMRS match and verdict.

### The takeaway

Experiment 1 is the reference: a window on the carrier's edge, PUCCH in its first column, and the scheduler's small allocations right next to it, which gave the densest map and all three constellations at once. Experiment 3 shows the same rule from the other side of a different carrier: clean 64-QAM in three windows near the top edge, and nothing at the centre. Small phones near both towers are regularly told to use 64-QAM; they're close to the tower, or the tower is generous. And even in Experiment 1, a good share of the busy cells are still pink or orange: with a 9-RB keyhole, some phones are simply wider than I can see, and some are too weak or too crowded to resolve.

---

## Part 18: the console, line by line

I haven't captured a console log from these runs yet, so this part explains each kind of line from what the code prints. The `x.xx` are placeholders, not measurements.

### Locking on

```
[sync] searching... CP correlation x.xx, contrast x.x (no uplink activity strong enough yet)
```
Not enough prefix correlation in the last 60 slots: either nothing is transmitting, or the window is off the carrier. It keeps trying every 15 ms of new samples.

```
[sync] locked: CP correlation x.xx (contrast x.x), grid offset ±xxxx.x Hz from the FFT bins (includes the 7.5 kHz uplink half-sub-carrier shift)
```
Part 5. The correlation must be at least 0.15 and the contrast at least 3. The offset is RTL error + 7.5 kHz, wrapped into ±7.5 kHz, so a value near ±7 kHz or near 0 can both be normal.

```
[learn] RB grid from allocation edges: phase φ (n of m edges)
```
Part 7. φ should be 0–4 for 9 complete RBs. (Older notes, and the comment on the window-centre entry in the flowgraph, call this the `[grid]` line.)

```
[learn] DMRS search: RB grid phase φ, DMRS in symbol i of the sync block's slot (n matching bursts, next best m) -> moving the slot grid by j symbols
[sync] slot grid moved by N samples (symbol j was the slot start)
[learn] slot grid moved; verifying with a new DMRS search
[learn] locked by DMRS search: RB grid phase φ (9 complete RBs), DMRS in symbol 3 (n matching bursts, next best m)
```
The message loop from Part 7, in four lines. The first time it's a coin toss whether the shift is needed at all (6 chances in 7). The last line also goes to Message Debug as `Uplink window locked: 9 complete resource blocks (1620 kHz), RB grid phase φ`.

```
[learn] DMRS search not conclusive yet: best n matching bursts (phase φ, symbol i), next best m (need >= 8 and 2x) | RB grid … Needs in-window LTE PUSCH bursts of 1..9 RBs.
```
Not enough small bursts inside the window. Normal for a while on a quiet carrier; if it never ends, the window is in a spot where every burst is wider than 9 RBs. Move towards an edge.

### Steady state

```
[sync] tracking: CFO ±xxxx.x Hz, CP correlation quality x.xx
```
Every 4000 slots (2 s). A slowly creeping CFO is the dongle's crystal warming up.

```
[why] slot N, data symbols [0, 1, 2, 4, 5, 6]:
  881.xxx MHz .. 881.xxx MHz (2 RB, xx dB): verdict 16QAM | busy tones/RB 12 12 | PUCCH test x.xx x.xx (>0.72 = PUCCH) | DMRS sym3 x.xx (next x.xx, need 0.65) | flatness per symbol … | touches window edge, partial RB busy
```
Once a second, one line per busy run in one slot. This is the line to send me when something looks odd. Field by field:
- **data symbols**: which symbols are used for data; 6 is missing when an SRS was detected;
- **the frequencies and size** of the run, and its strength above the noise floor;
- **verdict**: what ended up on the map for these RBs (it can be several, separated by `/`, if the run was split);
- **busy tones/RB**: busy sub-carriers in each RB; 6 or fewer → "narrower than one RB";
- **PUCCH test**: the score per RB; above 0.72 → PUCCH;
- **DMRS sym3**: the whole run's best DMRS match, the runner-up, and the threshold it had to clear;
- **flatness per symbol**: how much the power varies across the run in each symbol. The DMRS (symbol 3) is the flattest in a PUSCH burst;
- **touches window edge**: present if the run is cut.

```
[dmrs] DMRS: sequence group u = 29 in n of m slots -> group hopping OFF; PCI mod 30 = 29 (if the cell uses delta_ss = 0)
```
or
```
[dmrs] DMRS: group hopping ON; the hopping pattern of n slots fits PCI p (delta_ss = 0) -> …
```
Part 12. It's printed only when the finding changes, and also goes to Message Debug.

```
[pusch] last 10000 slots: x% with activity | n PUSCH allocations decoded: QPSK x% (MER x.x dB), 16QAM x% (MER x.x dB), 64QAM x% (MER x.x dB), unresolved x% | sizes 1RB:n 2RB:n … | skipped: n cut by the window edge, n without a DMRS match | PUCCH RB-slots n | sub-RB (narrower than 1 RB) RB-slots n | SRS symbols n | median DMRS SNR x.x dB | busy slots skipped for CPU: n
```
Every 10,000 slots (5 s), the summary:
- **with activity**: share of slots with anything busy in the window;
- **allocations decoded** per class, with the average MER of those accepted. Since MER is measured after acceptance, it's always above that grid's threshold;
- **sizes**: how many decoded allocations of each width;
- **cut / without a DMRS match**: bursts that ended up as 7, split by reason;
- **PUCCH, sub-RB, SRS** counts;
- **median DMRS SNR**: the typical signal quality of the phones it saw;
- **skipped for CPU**: busy slots the budget couldn't afford (Part 13).

### When it slips

```
[decoder] sync re-acquired: learning the slot structure again
```
The Sync block re-locked from scratch (a new epoch the decoder didn't ask for). Everything is learned again.

```
[health] only n of 400 in-window bursts matched a DMRS since lock: the lock is wrong or the bursts are not decodable here -> learning again
```
Part 7's health check.

```
[sync] WARNING: x.x s of samples queued - CPU is not keeping up (raise "Decode 1 frame in N")
```
The Sync block itself is falling behind. The advice in the brackets is out of date: there's no such control any more. Today the fix is to lower `cpu_budget`, or close other programs.

```
[decoder] slot N: <error message>
```
One slot raised a Python error. The decoder skips it and carries on, so the flowgraph never stops for one bad slot. If it repeats, the message says where to look.

---

## What I can't (and won't) decode

- **What the phones send.** Scrambled per phone and encrypted. And it's other people's traffic.
- **Phones wider than the window**, or cut by its edge. Most bursts on a lightly loaded carrier, unless the window sits at an edge.
- **PUCCH constellations.** Several phones share each PUCCH RB, separated by cyclic shifts that hop from symbol to symbol. Untangling them needs the PCI and the slot number, which the hopping analysis (Part 12) can provide. Not done yet.
- **NB-IoT uplink** in the "narrower than one RB" bursts: detected, not demodulated.
- **Uplink MIMO, 256-QAM on air, extended cyclic prefix**: not implemented or not tested.
- **Two phones on the same sub-carriers** (from neighbouring cells): with one antenna, a cloud.

---

## How to run it

1. **Find the cell's downlink** and run `lte_mib_qam.grc` on it: note the bandwidth (from the MIB) and the PCI.
2. **Uplink centre = downlink − 45 MHz.** For a 10 MHz carrier the occupied part is centre ± 4.5 MHz.
3. **Check it in Gqrx:** look for the PUCCH strip at an edge and bursts whose edges fall on a 180 kHz grid.
4. **Window centre = edge ± 0.81 MHz.** Enter it in **Window centre** (881.30 MHz for Experiment 1), set **RTL ppm** (34 here) and **gain** (30 dB to start, which was enough for Experiment 1; 35–40 at weak sites).
5. **Run.** Within a second or two: `[sync] locked`; within a few seconds of traffic: `[learn]` lines, possibly a shift, then `locked by DMRS search`. Then the map fills, constellations appear, `[why]` once a second, `[pusch]` every 5 s.
6. **Check the grid phase:** if the `[learn]` line reports φ above 4, move the window by ((φ + 4) mod 12 − 6) × 15 kHz.
7. **Check the cell:** the `DMRS:` line should say u = 29 (or PCI 389) on Telkomsel, u = 24 (or PCI 114) on the 945.2 MHz cell.

A few notes:

- **`searching…` forever:** no traffic, or the window is outside the carrier.
- **Map almost all pink:** most bursts are wider than the window. Move to an edge.
- **Every burst at one window edge shows as cut:** an always-busy RB (often PUCCH) is sitting just outside that edge. Move by one RB (0.18 MHz) so it's inside.
- **`busy slots skipped for CPU` large:** raise `cpu_budget` on a fast PC, or accept seeing a sample.
- **`O` characters in the console:** samples are being dropped. Close other programs.

---

## TODO

- **Capture the console in Experiment 1** (881.30 MHz): the `DMRS:` line (expect u = 29 or PCI 389), the `[pusch]` line, and `[why]` blocks for the orange 4-RB bars and for RB 3 (881.04–881.22 MHz), which sometimes passes the PUCCH test.
- **Identify the steady RB 37–39 signal and the RB 10 burst** on the 945.2 MHz cell, with `[why]` lines at 903.17 and 897.77 MHz.
- **Confirm the PCI cross-check on the 945.2 MHz cell** (u = 24 or PCI 114 at 903.89 MHz).
- **Confirm Band 5's bandwidth** from its MIB at 874.0 MHz before trying the lower edge at 825.31 MHz.
- **Fix the stale advice** in the Sync block's CPU warning, and rename the `[grid]` reference in the window-centre comment.
- **Make the PUSCH map honest about time:** mark skipped and quiet slots, so that a row is always one radio frame.
- **More speed** for busy carriers: a further-pruned split search, or numba if it installs painlessly.
- **PUCCH constellations**, using the PCI and slot number from the hopping analysis.

---

## Acknowledgements

- The **GNU Radio** project, and **radioconda** for making it painless on Windows.
- **3GPP**, for TS 36.211: the uplink chapter is dense, but everything this receiver relies on is in it.
- **srsRAN**, whose phone-side encoder generated every test signal this decoder was checked against, and whose DMRS tables I copied rather than typing 1,080 letters myself.
- **The phones around my desk**, which never knew they were being admired: especially whoever sits next to Telkomsel's lower carrier edge sending small QPSK and 16-QAM bursts, and whoever near the 945.2 MHz cell's tower gets told to use 64-QAM.

__[GNU RADIO PROJECT INDEX](https://handiko.github.io/GNU-Radio-Projects-Index/)__

