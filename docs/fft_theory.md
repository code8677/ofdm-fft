# FFT and IFFT Mathematical Theory

## 1. Discrete Fourier Transform (DFT) and Inverse DFT (IDFT)

For a sequence of $N$ complex time-domain samples $x[n]$ ($n = 0, 1, \dots, N-1$), the **Discrete Fourier Transform** is:

$$X[k] = \sum_{n=0}^{N-1} x[n] \, W_N^{kn}, \qquad k = 0, 1, \dots, N-1$$

where the **twiddle factor** (principal $N$-th root of unity) is:

$$W_N = e^{-j \frac{2\pi}{N}}, \qquad W_N^k = \cos\left(\frac{2\pi k}{N}\right) - j \sin\left(\frac{2\pi k}{N}\right)$$

The **Inverse Discrete Fourier Transform** reconstructs $x[n]$ from $X[k]$:

$$x[n] = \frac{1}{N} \sum_{k=0}^{N-1} X[k] \, W_N^{-kn}, \qquad n = 0, 1, \dots, N-1$$

For $N = 64$:
- Direct DFT computation requires $N^2 = 4096$ complex multiplications and $N(N-1) = 4032$ complex additions per frame.
- Radix-2 Cooley-Tukey FFT exploits periodicity ($W_N^{k+N} = W_N^k$) and symmetry ($W_N^{k+N/2} = -W_N^k$) to reduce complexity to:

$$\frac{N}{2} \log_2 N = 32 \times 6 = 192 \text{ butterfly operations}$$

That is a **21.3x** reduction in multiplications compared to the direct DFT!

---

## 2. Radix-2 Decimation-in-Frequency (DIF) Derivation

Split the DFT output index $k$ into **even** ($k = 2m$) and **odd** ($k = 2m + 1$) bins, and split the input sum into its first half ($n = 0, \dots, N/2 - 1$) and second half ($n + N/2$):

$$X[k] = \sum_{n=0}^{N/2-1} x[n] W_N^{kn} + \sum_{n=0}^{N/2-1} x\left[n + \frac{N}{2}\right] W_N^{k(n + N/2)}$$

Since $W_N^{kN/2} = e^{-j\pi k} = (-1)^k$:

$$X[k] = \sum_{n=0}^{N/2-1} \left( x[n] + (-1)^k x\left[n + \frac{N}{2}\right] \right) W_N^{kn}$$

Separating even and odd $k$:

- **Even bins ($k = 2m$, so $(-1)^k = +1$):**
  $$X[2m] = \sum_{n=0}^{N/2-1} \underbrace{\left( x[n] + x\left[n + \frac{N}{2}\right] \right)}_{u[n]} W_{N/2}^{mn}$$

- **Odd bins ($k = 2m + 1$, so $(-1)^k = -1$):**
  $$X[2m + 1] = \sum_{n=0}^{N/2-1} \underbrace{\left( x[n] - x\left[n + \frac{N}{2}\right] \right) W_N^{n}}_{v[n]} W_{N/2}^{mn}$$

### The Radix-2 DIF Butterfly

For each pair $(a, b) = (x[n], x[n + N/2])$:

```text
  a ---->(+)----> u = a + b                (Upper / Sum output -> even sub-DFT)
           \ /
            X
           / \
  b ---->(-)----> (a - b) --->[ × W_N^n ]---> v = (a - b) · W_N^n   (Lower / Diff output -> odd sub-DFT)
```

Applying this decomposition recursively $\log_2 64 = 6$ times splits the 64-point DFT into two 32-point DFTs, four 16-point DFTs, ..., down to thirty-two 2-point DFTs.

### Bit-Reversed Output Ordering

Because each stage splits outputs into even (`LSB = 0`) and odd (`LSB = 1`) groups from MSB to LSB:
- Input enters in **natural order**: $x[0], x[1], \dots, x[63]$.
- Output emerges in **6-bit bit-reversed order**: $Y[m] = X[\mathrm{bitrev}_6(m)]$.

Example:
- $m = 1 = (000001)_2 \implies \mathrm{bitrev}_6(1) = (100000)_2 = 32$, so $Y[1] = X[32]$.
- $m = 3 = (000011)_2 \implies \mathrm{bitrev}_6(3) = (110000)_2 = 48$, so $Y[3] = X[48]$.
- $m = 0, 12, 27, 36, 51, 63$ are palindromic in 6 bits and stay in place.

---

## 3. IFFT via the Conjugation Property

Take the complex conjugate of the FFT of the conjugated input $X^*[k]$:

$$\left( \sum_{k=0}^{N-1} X^*[k] \, e^{-j\frac{2\pi kn}{N}} \right)^* = \sum_{k=0}^{N-1} X[k] \, e^{+j\frac{2\pi kn}{N}} = N \cdot x[n]$$

Therefore:

$$\mathrm{IFFT}(X) = \frac{1}{N} \left( \mathrm{FFT}(X^*) \right)^*$$

### FFT vs. IFFT Scaling Relationship

With **1-bit right-shift (`÷ 2`) at every Radix-2 stage** across 6 stages, the hardware FFT core computes:

$$Y_{\mathrm{core}}[k] = \frac{1}{2^6} \sum_{n=0}^{63} x[n] W_{64}^{kn} = \frac{1}{64} X_{\mathrm{DFT}}[k]$$

Look how cleanly both transforms behave:

| Transform | Core Scaling (`÷ 2` × 6 stages) | Relationship to Mathematical Transform |
| --- | --- | --- |
| **IFFT** | `1/64` built-in | $x_{\mathrm{hw}}[n] = \frac{1}{64} (\mathrm{FFT}(X^*))^* = x_{\mathrm{IDFT}}[n]$ (**exact 1/64 normalization!**) |
| **FFT** (scaled mode `6'b111111`) | `1/64` built-in | $X_{\mathrm{hw}}[k] = \frac{1}{64} X_{\mathrm{DFT}}[k]$ (block exponent $+6$, so $X_{\mathrm{DFT}}[k] = 64 \cdot X_{\mathrm{hw}}[k]$) |
| **FFT** (unscaled mode `6'b000000`) | `1` (no shift) | $X_{\mathrm{hw}}[k] = X_{\mathrm{DFT}}[k]$ (requires headroom, e.g., 24-bit path or bounded input $\|x\| < 1/64$) |

### Worked Small Example ($N = 4$)

Let $x = [1, 0, 0, 0]$ (impulse):
- Unscaled DFT: $X = [1, 1, 1, 1]$ (constant magnitude `1`, phase `0`).
- Scaled by `1/4` (`÷2` per stage × 2 stages): $X_{\mathrm{scaled}} = [0.25, 0.25, 0.25, 0.25]$.
- IFFT of $X = [1, 1, 1, 1]$ using conjugation + `1/4` scaling:
  - $X^* = [1, 1, 1, 1]$
  - $\mathrm{FFT}(X^*)/4 = [1, 0, 0, 0]$
  - conjugate = $[1, 0, 0, 0] = x$!

---

## 4. Twiddle Factor Properties for $N = 64$

For stage $s \in \{0, 1, 2, 3, 4, 5\}$ with sub-DFT size $M = 64 / 2^s$ and delay length $L_s = M / 2$:

$$W_M^k = e^{-j \frac{2\pi k}{M}} = e^{-j \frac{2\pi (2^s k)}{64}} = W_{64}^{2^s k}, \qquad k = 0, 1, \dots, L_s - 1$$

Because $2^s k \le 31$ for every stage $s \in \{0,\dots,5\}$ and $k \in \{0,\dots,L_s - 1\}$, **only 32 complex twiddle factors** ($W_{64}^0, \dots, W_{64}^{31}$) are needed in ROM for the entire 64-point FFT!

Special exact values:
- $W_{64}^0 = 1 + 0j$ (all stages when $k=0$, and Stage 5 always).
- $W_{64}^{16} = W_4^1 = 0 - 1j$ (Stage 4 when $k=1$: exact rotation $(a+jb)(-j) = b - ja$).
- $W_{64}^8 = \frac{\sqrt{2}}{2} - j\frac{\sqrt{2}}{2} \approx 0.707107 - j 0.707107$.
- $W_{64}^{24} = -\frac{\sqrt{2}}{2} - j\frac{\sqrt{2}}{2} \approx -0.707107 - j 0.707107$.
