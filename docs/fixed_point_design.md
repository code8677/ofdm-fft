# Fixed-Point Arithmetic Design

## 1. Number Format (`Q1.15` and `Q1.23`)

A signed two's-complement fixed-point number $Q(1).(F)$ with total width $W = F + 1$ bits represents integer $I \in [-2^{W-1}, 2^{W-1}-1]$ as:

$$v = \frac{I}{2^F}$$

| Configuration | `DATA_W` | Fractional Bits `F` | Integer Range | Representable Value Range | Resolution (1 LSB) |
| --- | :---: | :---: | :---: | :---: | :---: |
| **Baseline (16-bit Q1.15)** | 16 | 15 | $[-32768, +32767]$ | $[-1.0, +0.99996948]$ | $2^{-15} \approx 3.05 \times 10^{-5}$ |
| **High-Precision (24-bit Q1.23)** | 24 | 23 | $[-8388608, +8388607]$ | $[-1.0, +0.99999988]$ | $2^{-23} \approx 1.19 \times 10^{-7}$ |

**Important Q1.15 boundary note**: $+1.0$ cannot be represented exactly in Q1.15 because $1.0 \times 2^{15} = +32768$ exceeds $+32767$. Coefficients and samples equal to $+1.0$ (such as $W_{64}^0 = 1 + 0j$) saturate to `+32767` (`0x7FFF`, error $= -3.05 \times 10^{-5}$). Negative $-1.0$ is represented **exactly** as `-32768` (`0x8000`).

---

## 2. Bit Growth in Butterfly and Complex Multiplication

### Butterfly Addition / Subtraction (`complex_add_sub.v`)

For two $W$-bit signed operands $a, b \in [-2^{W-1}, 2^{W-1}-1]$:
- $a + b$ and $a - b$ require **$W + 1$ signed bits** (1 bit of growth per Radix-2 stage).
- Across 6 unscaled stages, total worst-case growth is **6 bits** (gain up to $2^6 = 64$).

### Complex Multiplication (`complex_multiplier.v`)

For $(a_r + j a_i)(w_r + j w_i)$ with $a$ of width `DATA_W` and twiddle $w$ of width `TW_W` (`F_tw = TW_W - 1`):

$$p_1 = a_r w_r, \quad p_2 = a_i w_i, \quad p_3 = a_r w_i, \quad p_4 = a_i w_r$$
$$y_r = p_1 - p_2, \qquad y_i = p_3 + p_4$$

- Each product $p_m$ needs `DATA_W + TW_W` signed bits (e.g., `16 + 16 = 32` bits).
- Note the corner case: $(-2^{15}) \times (-2^{15}) = +2^{30}$, and adding two of them yields $+2^{31}$, which overflows signed 32-bit!
- Therefore `sum_re` and `sum_im` are computed at **`DATA_W + TW_W + 1` bits** (33 bits for 16-bit, 49 bits for 24-bit) — **zero hidden intermediate overflow**.
- Shifting right by `F_tw = TW_W - 1` (`15` or `23`) brings the result back to `DATA_W` fractional bits before rounding and saturation.

### Optional 3-Multiplier Gauss Complex Multiply (`USE_GAUSS_MULT = 1`)

$$k_1 = w_r (a_r + a_i), \quad k_2 = a_r (w_i - w_r), \quad k_3 = a_i (w_r + w_i)$$
$$y_r = k_1 - k_3, \qquad y_i = k_1 + k_2$$

Saves **1 multiplier per complex multiply** (3 instead of 4; 12 DSPs instead of 16 across the 4 non-trivial stages) at the cost of 3 wider pre-adders (`DATA_W+1` / `TW_W+1`) and extra routing.

---

## 3. Rounding vs. Truncation (`fxp_round.v`)

Right-shifting a signed value by $S$ bits discards $S$ fractional bits:

| `ROUND_MODE` | Name | Behavior | DC Bias | Extra Hardware |
| :---: | :--- | :--- | :---: | :--- |
| `0` | **Truncation** (`floor`) | Simply drop bottom $S$ bits (`x >>> S`) | $-0.5$ LSB bias | Zero logic |
| `1` | **Round-Half-Up** | Add $2^{S-1}$ then drop bottom $S$ bits | Slight $+0.5$ tie bias | 1 adder |
| `2` | **Round-Half-to-Even** (Default, convergent) | Ties (`frac == 0.5`) round to nearest **even** LSB | **Unbiased (0 DC bias!)** | 1 adder + sticky OR |

In a 6-stage FFT pipeline, truncation bias accumulates across all 6 stages, raising the noise floor and creating an unwanted DC spur. **Convergent round-half-to-even** eliminates the bias completely.

---

## 4. Overflow Handling: Saturation vs. Wraparound (`fxp_saturate.v`)

- **Wraparound (`SAT_EN = 0`)**: Discards MSBs silently. A single `+1` overflow wraps from $+0.99997$ directly to $-1.0$, creating a catastrophic ~2.0 full-scale impulse glitch (huge EVM spike!).
- **Saturation (`SAT_EN = 1`, Default)**: Checks upper sign-extension bits; if value $> 2^{W-1}-1$, clamps to $+(2^{W-1}-1)$; if value $< -2^{W-1}$, clamps to $-2^{W-1}$; asserts `overflow = 1`!

---

## 5. Scaling Strategies (`SCALE_SCHED[5:0]`)

Bit `s` of `SCALE_SCHED` enables a `÷ 2` (`>>> 1` with rounding) at stage `s`:

| Strategy | `SCALE_SCHED` | Total Core Gain | Overflow Risk | Typical Use Case |
| --- | :---: | :---: | :---: | :--- |
| **Per-stage 1-bit scaling** (Default) | `6'b111111` | `1/64` | **Zero** for any $\|x\| \le 1$ (since $\|a \pm b\|/2 \le 1$, though unit-circle rotation can hit $\sqrt{2}$ on rare diagonal phases and is safely clamped by saturation!) | Default 16-bit FFT/IFFT; exact `1/64` IFFT normalization |
| **Half-rate scaling** | `6'b101010` | `1/8` | Moderate (needs crest-factor headroom, e.g., $\|x\| \le 1/8$) | Higher SQNR experiment for low-amplitude signals |
| **Unscaled** | `6'b000000` | `1` | High in 16-bit unless $\|x\| < 1/64$ | Exact unscaled DFT comparison & `IFFT(FFT(x))` chain test |

Note on diagonal rotation overshoot: For $a = 0.9 + j 0.9$, $|a| = 1.27 > 1$. When multiplied by $W_{64}^8 = 0.707 - j0.707$, the real part reaches $1.27$, exceeding Q1.15 `[−1, +1)`. Thus even with 1-bit-per-stage scaling, **saturation** is essential whenever $|x[n]|$ can exceed $1/\sqrt{2} \approx 0.707$ on complex inputs! For unit-circle inputs ($|x[n]| \le 1$ in magnitude, not square), $|a \pm b|/2 \le 1$ and rotation preserves magnitude $|z W| = |z| \le 1$, so overflow never occurs!

---

## 6. Quantization Noise Analysis

For rounding step size $\Delta = 2^{-F}$:
- Single rounding noise variance (uniform over $[-\Delta/2, +\Delta/2]$): $\sigma_q^2 = \Delta^2 / 12$.
- Theoretical SQNR for a full-scale sine wave in $W$-bit fixed-point is:
  $$\mathrm{SQNR}_{\mathrm{ideal}} \approx 6.02 W + 1.76 \text{ dB}$$
  - 16-bit: $\approx 98$ dB theoretical input dynamic range; with 6 stages of `÷ 2` scaling and rounding in a 16-bit FFT, effective output SQNR depends on signal crest factor (typically ~60–80 dB for full-scale random complex signals — exact measured values are generated in `results/accuracy/`).
  - 24-bit: adds 8 bits $\approx +48$ dB noise-floor margin!
