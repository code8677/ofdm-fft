# 64-Point Radix-2 SDF Architecture and Data Schedule

## 1. Why Single-Path Delay Feedback (SDF)?

A naive parallel FFT uses $32 \times 6 = 192$ butterflies and massive routing. A single-butterfly iterative FFT saves area but needs $> 192$ cycles per frame and cannot stream continuously.

**Radix-2 SDF** (He & Torkelson, 1996) sits at the sweet spot for streaming FPGA DSP:
- Only **6 butterfly units** ($\log_2 N$) — one per stage.
- Only **63 complex words** ($N - 1 = 32 + 16 + 8 + 4 + 2 + 1$) of delay-line memory.
- Only **4 non-trivial complex multipliers** (Stages 0–3; Stage 4 is trivial `-j` rotation, Stage 5 has no multiply).
- **Continuous streaming throughput**: **1 complex sample per clock cycle** (1 64-point frame every 64 cycles) after pipeline fill!

---

## 2. Internal Structure of Each SDF Stage

Each stage `s` has delay length $L = 2^{5-s}$ (`32, 16, 8, 4, 2, 1`):

```text
                                +------------------+
              +---------------->|   FIFO Delay L   |----------------+
              |                 | (holds x[n] or   |                |
              |   +----------+  |  pending diff)   |                |
  x_in ------>+-->|  MUX /   |  +------------------+                |
              |   |  BF      |<-------------------------------------+
              |   |  (+, -)  |       d_out (x[n] or diff[n])
              |   +----+-----+
              |        |
              |   sum  | (when in_idx >= L, unmultiplied)
              |        +--------------------------->+------------------+
              |                                     | Bypass Delay     |---+
              |   diff (pushed into FIFO)           | (MULT_LAT cycles)|   |
              |                                     +------------------+   v
              |   d_out (when draining diff)                              MUX ---> out_re/im
              +------------------------------------>+------------------+   ^
                                                    | Twiddle Mult     |---+
                                                    | (× W_{2L}^tw_cnt)|
                                                    +------------------+
```

### Exact FIFO + Drain Control State Machine (Handles Continuous, Gaps, Bubbles & Backpressure)

Rather than a fragile free-running counter that breaks when `in_valid` drops between frames or bubbles inside a frame, every stage tracks:
- `fifo` of depth `L` (`delay_line.v`), storing pending `x[n]` (before butterfly) or pending `diff[n]` (after butterfly).
- `in_idx` in `0 .. 2L - 1`: tracks position of the *incoming* sample within the current `2L`-sample block.
- `drain_rem` in `0 .. L`: number of `diff` samples remaining at the head of the FIFO from the previous `2L`-sample block.
- `tw_cnt` in `0 .. L - 1`: twiddle index `k` for the `diff` currently being drained.
- Global stall enable `en`: when downstream deasserts `out_ready`, `en` freezes **every** register, FIFO pointer, butterfly, multiplier, and counter simultaneously — zero data loss or reordering!

On every cycle where `en == 1`:

| Condition | FIFO Pop? | FIFO Push? | Butterfly Active? | Stage Output Sent to Mult/Bypass |
| --- | --- | --- | --- | --- |
| `in_idx < L`, `drain_rem > 0`, `in_valid == 1` (continuous stream) | Yes (`diff`) | Yes (`x_in`) | No | `diff` -> **Twiddle Mult** with `W_{2L}^{tw_cnt}`, `tw_cnt++`, `drain_rem--`, `in_idx++` |
| `in_idx < L`, `drain_rem > 0`, `in_valid == 0` (frame gap / flush) | Yes (`diff`) | No | No | `diff` -> **Twiddle Mult** with `W_{2L}^{tw_cnt}`, `tw_cnt++`, `drain_rem--` (`in_idx` holds!) |
| `in_idx < L`, `drain_rem == 0`, `in_valid == 1` (initial fill) | No | Yes (`x_in`) | No | None (`valid = 0`), `in_idx++` |
| `in_idx >= L`, `in_valid == 1` (butterfly phase) | Yes (`x[n]`) | Yes (`diff`) | Yes | `sum` -> **Bypass Delay**, `in_idx++`; on wrap `2L-1 -> 0`, set `drain_rem = L`, `tw_cnt = 0` |
| Otherwise (`in_valid == 0` and `drain_rem == 0`) | No | No | No | None (`valid = 0`) |

**Correctness Invariant**: At all times, `fifo_cnt <= L` and all pending `diff` samples sit strictly ahead of any newly arriving `x[n]` samples. Moreover, `sum` (only emitted when `in_idx >= L`, where `drain_rem == 0`) and `diff` (only emitted when `drain_rem > 0`, where `in_idx < L`) are **mutually exclusive**, so they never collide at the output multiplexer!

---

## 3. Stage-by-Stage Data & Twiddle Schedule (64-Point DIF)

| Stage | Sub-DFT Size `2L` | Delay Length `L` | Blocks per Frame | ROM Address Formula | Twiddle Factors Used | Multiplier Type | Stage Pipe Latency (cycles)* |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **0** | 64 | **32** | 1 | `k << 0` (`k = 0..31`) | $W_{64}^0, W_{64}^1, \dots, W_{64}^{31}$ | `complex_multiplier` + `twiddle_rom` | `1 (BF) + 3 (Mult) = 4` |
| **1** | 32 | **16** | 2 | `k << 1` (`k = 0..15`) | $W_{64}^0, W_{64}^2, \dots, W_{64}^{30}$ | `complex_multiplier` + `twiddle_rom` | `1 (BF) + 3 (Mult) = 4` |
| **2** | 16 | **8** | 4 | `k << 2` (`k = 0..7`) | $W_{64}^0, W_{64}^4, \dots, W_{64}^{28}$ | `complex_multiplier` + `twiddle_rom` | `1 (BF) + 3 (Mult) = 4` |
| **3** | 8 | **4** | 8 | `k << 3` (`k = 0..3`) | $W_{64}^0, W_{64}^8, W_{64}^{16}, W_{64}^{24}$ | `complex_multiplier` + `twiddle_rom` | `1 (BF) + 3 (Mult) = 4` |
| **4** | 4 | **2** | 16 | Trivial (`k = 0, 1`) | $W_{64}^0 = 1,\; W_{64}^{16} = -j$ | Exact rotator (0 DSPs) | `1 (BF) + 1 (Rot) = 2` |
| **5** | 2 | **1** | 32 | None | $W_{64}^0 = 1$ | Passthrough (0 DSPs) | `1 (BF) = 1` |

*\*Total SDF core latency measured in Icarus Verilog simulation from `x[0]` accepted to bit-reversed `Y[0] = X[0]` output valid is **78 clock cycles** (delay lengths `32+16+8+4+2+1 = 63` plus matched pipeline registers across stages 0–5: `3+3+3+3+1+1 = 14`, plus 1 cycle of input/output edge registration). With the ping-pong natural-order reorder buffer enabled (`BIT_REV_OUT=0`), total measured frame-start latency is **143 clock cycles** (`+64` collect cycles `+1` registered read cycle).*

### Stage 0 Timing Trace (Single Frame `x[0..63]`, Delay `L = 32`)

| Cycle (relative to `x[0]`) | `in_idx` | `in_valid` | Input | Action | Core Stage-0 Output (before 4-cycle pipe) |
| :---: | :---: | :---: | :---: | :--- | :--- |
| `0..31` | `0..31` | `1` | `x[0..31]` | Push into FIFO (`drain_rem=0`) | Invalid |
| `32..63` | `32..63` | `1` | `x[32..63]` | Pop `x[n]`, Butterfly, push `diff[n]` | `sum[0..31] = (x[n]+x[n+32]) >>> s` |
| `64..95` | `0` (drain) | `0` (or Frame 2 `x2[0..31]`) | none (or `x2[0..31]`) | Pop `diff[n]`, mult by `W_64^n` (push `x2[n]` if streaming!) | `diff[0..31] · W_64^{0..31}` |

Notice that during **continuous streaming**, cycles `64..95` overlap Frame 2's fill phase with Frame 1's drain phase! **Zero cycles are lost between frames.**

### Bit-Reversal Reorder (`bit_reverse_reorder.v`)

- Double-buffered ping-pong memory: 2 banks × 64 complex samples (`bank0`, `bank1`).
- Writer places incoming sample `m` (`0..63`) into `wr_bank[bitrev6(m)]`.
- As soon as `m = 63` writes, the banks swap: the completed bank becomes `rd_bank` and streams out addresses `0, 1, ..., 63` in natural frequency order at 1 sample/clock while the next frame writes into the other bank!
